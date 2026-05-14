#!/bin/bash
set -e

echo "Initial PS_ENVIRONMENT=$PS_ENVIRONMENT"

# In GitHub Actions, GITHUB_HEAD_REF is only set for pull request events
if [ -n "$GITHUB_HEAD_REF" ]; then
  echo "[deploy.sh] Detected GitHub Actions PR: GITHUB_HEAD_REF=$GITHUB_HEAD_REF"
  export PS_ENVIRONMENT="$GITHUB_HEAD_REF"
else
  # Gitlab - Override the PS_ENVIRONMENT if we are not in the main branch
  if [ -n "$CI_COMMIT_REF_NAME" ]; then
    export BRANCH=$CI_COMMIT_REF_NAME
    if [[ -n "$BRANCH" && "$BRANCH" != "main" && "$BRANCH" != *-hotfix && ! "$BRANCH" =~ release.* ]]; then
      echo "[deploy.sh] GitLab MR, BRANCH=$BRANCH"
      export PS_ENVIRONMENT=`echo $BRANCH | sed "s~^[^/]*/\(.*\)$~$PS_ENVIRONMENT/\1~"`
    fi
  fi
fi

echo "Final PS_ENVIRONMENT=$PS_ENVIRONMENT"

npm run deploy:cd

if [ "$PS_ENVIRONMENT" == "dev" ]; then
echo Deploy the feature flags
node node_modules/@ps-refarch/feature-flag/dist/manage-main.js --apikey $LD_API_KEY
fi
