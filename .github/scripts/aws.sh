#!/bin/bash
set -e
 
mkdir -p ~/.aws
touch ~/.aws/credentials
chmod 700 ~/.aws/credentials
echo "[default]" >>~/.aws/credentials
echo "aws_access_key_id=$AWS_ACCESS_KEY_ID" >>~/.aws/credentials
echo "aws_secret_access_key=$AWS_SECRET_ACCESS_KEY" >>~/.aws/credentials
touch ~/.aws/config
chmod 700 ~/.aws/config
echo "[default]" >>~/.aws/config
echo "region = $AWS_DEFAULT_REGION" >>~/.aws/config
# Install AWS command line (like to find a different image, but it's not worth a lot of effort)
# apt update && apt install curl zip jq -y
# apt install curl zip jq -y
# curl "https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip" -o "awscliv2.zip"
# unzip -qq awscliv2.zip
# ./aws/install
aws --version