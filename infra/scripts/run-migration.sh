#!/usr/bin/env bash
# Run the database migration as a one-off ECS task and fail unless it exits with code 0.
#
# Called by Terraform (terraform_data.migrate in modules/app) in the middle of an apply, after
# the database and the new task definition exist and before the API and worker are updated.
# Everything it needs arrives as environment variables, so it can also be run by hand:
#
#   CLUSTER=incivra-dev TASK_DEFINITION=<arn> SUBNETS=subnet-a,subnet-b \
#   SECURITY_GROUP=sg-123 LOG_GROUP=/incivra-dev/migrate bash infra/scripts/run-migration.sh
#
# RUN_MIGRATIONS=false skips it. The pipeline uses that for a rollback: an older image does not
# know the newer schema and would refuse to run.
set -euo pipefail

if [[ "${RUN_MIGRATIONS:-true}" != "true" ]]; then
  echo "Migration skipped (RUN_MIGRATIONS=${RUN_MIGRATIONS})."
  exit 0
fi

: "${CLUSTER:?}" "${TASK_DEFINITION:?}" "${SUBNETS:?}" "${SECURITY_GROUP:?}"

echo "Starting the migration task on cluster ${CLUSTER}"
task_arn=$(aws ecs run-task \
  --cluster "${CLUSTER}" \
  --task-definition "${TASK_DEFINITION}" \
  --launch-type FARGATE \
  --network-configuration "awsvpcConfiguration={subnets=[${SUBNETS}],securityGroups=[${SECURITY_GROUP}],assignPublicIp=DISABLED}" \
  --query 'tasks[0].taskArn' --output text)

if [[ -z "${task_arn}" || "${task_arn}" == "None" ]]; then
  echo "ERROR: ECS did not start the migration task" >&2
  exit 1
fi
echo "Task: ${task_arn}"

aws ecs wait tasks-stopped --cluster "${CLUSTER}" --tasks "${task_arn}"

exit_code=$(aws ecs describe-tasks --cluster "${CLUSTER}" --tasks "${task_arn}" \
  --query 'tasks[0].containers[0].exitCode' --output text)
echo "Migration task exit code: ${exit_code}"

if [[ "${exit_code}" != "0" ]]; then
  reason=$(aws ecs describe-tasks --cluster "${CLUSTER}" --tasks "${task_arn}" \
    --query 'tasks[0].[stopCode,stoppedReason]' --output text)
  echo "ERROR: the migration failed (${reason})" >&2
  if [[ -n "${LOG_GROUP:-}" ]]; then
    echo "--- last log lines ---" >&2
    aws logs get-log-events --log-group-name "${LOG_GROUP}" \
      --log-stream-name "migrate/migrate/${task_arn##*/}" --limit 40 \
      --query 'events[].message' --output text >&2 || true
  fi
  exit 1
fi
