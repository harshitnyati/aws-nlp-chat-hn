#!/bin/bash
set -e

# Check if there are any file changes other than build-start.txt
if [[ -n $(git status -s | grep -v "build-start.txt") ]]; then

    # Configure the Git user
    git config user.email "svc.af.gitlab@powerschool.com"
    git config user.name "GitLab DS Ops"

    # Set up SSH for access to the remote repo - using deploy keys 
    # https://docs.gitlab.com/ee/user/project/deploy_keys/
    mkdir -p ~/.ssh/
    echo "$DS_OPS_SSH_PRIVATE_KEY" | base64 --decode | tr -d '\r' > ~/.ssh/code_style_push
    chmod 600 ~/.ssh/code_style_push
    eval "$(ssh-agent -s)"
    ssh-add ~/.ssh/code_style_push
    echo "StrictHostKeyChecking no" >> ~/.ssh/config
    
    # TODO: Set the remote SSH URL for the repo (copy it from repo )
    git remote set-url --push origin git@gitlab.com:powerschoolgroup/new-solutions/data-science/pbfda/pbfda-chatbot.git

    # Stash the build-start.txt file
    git stash push -- build-start.txt

    # Checkout to a new or existing branch and commit changes
    echo ">>> Creating a new branch and pushing changes <<<"

    MR_BRANCH_NAME="$CI_COMMIT_REF_NAME-fmt" # format/env-branch-name

    git fetch || true

    git show-branch $MR_BRANCH_NAME &>/dev/null && git checkout $MR_BRANCH_NAME || git checkout -b $MR_BRANCH_NAME

    git add .  # Git add all files
    git commit -m "CI: Auto lint and format code - $CI_COMMIT_REF_NAME"

    echo ">>> Pushing changes to remote <<<"

    git push --force origin HEAD:$MR_BRANCH_NAME # force push changes from the current branch to the format branch

    echo ">>> Pushed changes to remote <<<"

    echo ">>> Creating MR <<<"
    
    # create MR
    curl --request POST --header "PRIVATE-TOKEN: $DS_OPS_GITLAB_PAT" \
        --data "source_branch=$MR_BRANCH_NAME" \
        --data "target_branch=$CI_COMMIT_REF_NAME" \
        --data "title=CI: Auto lint and format code - $CI_COMMIT_REF_NAME" \
        --data "description=Auto-generated MR with formatting and linting fixes" \
        --data "labels=linting,formatting,auto-mr" \
        "https://gitlab.com/api/v4/projects/$CI_PROJECT_ID/merge_requests"

    # Exit the pipeline after creating the MR with linting and formatting changes
    echo ">>> Exiting on successful creation of MR with code changes <<<"
    exit 1
else
   echo ">>> No code changes, continuing with the pipeline <<<"
fi