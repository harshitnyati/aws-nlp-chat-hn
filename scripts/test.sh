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
  echo npx ts-node src/util/build-dashboard-payload.ts --type integration --unit-test-infile test-unit.log --product-name "$DASHBOARD_PRODUCT_NAME" --start-time $START_TIME --api-key $DASHBOARD_API_KEY

  npx ts-node src/util/build-dashboard-payload.ts --type integration --unit-test-infile test-unit.log --product-name "$DASHBOARD_PRODUCT_NAME" --start-time $START_TIME --api-key $DASHBOARD_API_KEY
else
  npm run test:unit
fi