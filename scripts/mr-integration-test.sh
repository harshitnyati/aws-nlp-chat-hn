#!/bin/bash
set -e

# Override the PS_ENVIRONMENT if we are not in the main branch
export BRANCH=$CI_COMMIT_REF_NAME
if [[ "$BRANCH" != "main" && ! "$BRANCH" =~ release* ]]; then
  export PS_ENVIRONMENT=`echo $BRANCH | sed "s~^[^/]*/\(.*\)$~$PS_ENVIRONMENT/\1~"`
fi

echo "Final PS_ENVIRONMENT=$PS_ENVIRONMENT"

# Run the MR integration tests
npx ts-node ./scripts/test-integration.ts
