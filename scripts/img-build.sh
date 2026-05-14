#!/bin/bash
set -e
echo $PS_ENVIRONMENT
echo "starting docker image build for ${PS_ENVIRONMENT} environment"
ACC_INFO_OBJ=$(jq --arg PS_ENVIRONMENT "$PS_ENVIRONMENT"  '.[$PS_ENVIRONMENT]' account-env.json)
export ACC_ID=$(echo $ACC_INFO_OBJ | jq -r '.env.account')
export ACC_REGION=$(echo $ACC_INFO_OBJ | jq -r '.env.region')
export REPO_NAME=$(echo $ACC_INFO_OBJ | jq -r '.ecrRepo')
export ECRBASEURL="${ACC_ID}.dkr.ecr.${ACC_REGION}.amazonaws.com"
export REPOSITORY_URI=${ECRBASEURL}/${REPO_NAME}
#aws ecr get-login-password --region ${ACC_REGION} | docker login --username AWS --password-stdin ${ECRBASEURL}
export MAIN_DIR=${PWD}
if [ -z "$CI_COMMIT_SHA" ]
then
   COMMIT_ID=$(git rev-parse HEAD)
else
   COMMIT_ID=$CI_COMMIT_SHA
fi
# cd src/functions/qualitychecks/
# echo "building qualitychecks job"
# docker build -t $REPOSITORY_URI:mcq_quality_checks .
# docker tag $REPOSITORY_URI:mcq_quality_checks $REPOSITORY_URI:mcq_quality_checks_$COMMIT_ID
# docker push $REPOSITORY_URI:mcq_quality_checks_$COMMIT_ID
# echo "pushed qualitychecks job"
cd ${MAIN_DIR}