#!/bin/bash

# Don't fail on failure - yet anyway - if we're doing the API. Otherwise fail immediately.
if [ -n "$DASHBOARD_API_KEY" ]; then
  set +e
else
  set -e
fi

# Want API, and now we can exit on failure
if [ -n "$DASHBOARD_API_KEY" ]; then
  export START_TIME=`cat build-start.txt`
  echo "build started at $START_TIME"

  npm run test:unit >test-unit.log 2>&1
  cat test-unit.log

  set -e
  echo npx ts-node src/util/build-dashboard-payload.ts --type commit --unit-test-infile test-unit.log --product-name "$DASHBOARD_PRODUCT_NAME" --sub-section merge-request --start-time $START_TIME --api-key $DASHBOARD_API_KEY

  npx ts-node src/util/build-dashboard-payload.ts --type commit --unit-test-infile test-unit.log --product-name "$DASHBOARD_PRODUCT_NAME" --sub-section merge-request --start-time $START_TIME --api-key $DASHBOARD_API_KEY
else
  npm run test:unit
fi

# We should have access to AWS account info here. But if we don't, don't do the diff.
if [ -z $AWS_ACCESS_KEY_ID ] || [ -z $AWS_DEFAULT_REGION ] || [ -z $AWS_SECRET_ACCESS_KEY ] 
then
  echo "AWS Account info not configured, can't do cdk diff." | bash ./scripts/comment-mr.sh
else
  # Do a cdk diff to determine what changes will be made.
  npm run diff |& bash ./scripts/comment-mr.sh --cdkwrap
fi
