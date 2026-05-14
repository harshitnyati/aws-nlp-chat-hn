#!/bin/bash
set -e

echo "logging in with CI_ARTIFACTORY_TOKEN"
touch ~/.npmrc
echo "always-auth=true" >>~/.npmrc
echo "registry=https://artifactory.powerschoolcorp.com/artifactory/api/npm/ps-npm/" >>~/.npmrc
echo "//artifactory.powerschoolcorp.com/artifactory/api/npm/ps-npm/:_authToken=$CI_ARTIFACTORY_TOKEN" >>~/.npmrc
cat ~/.npmrc
echo "End of token:"
expr substr "$CI_ARTIFACTORY_TOKEN" 800 9999