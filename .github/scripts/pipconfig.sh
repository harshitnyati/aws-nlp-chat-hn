#!/bin/bash
set -e


echo "logging in with CI_ARTIFACTORY_TOKEN for pip"
mkdir -p ~/.pip && touch ~/.pip/pip.conf
echo "[global]" >> ~/.pip/pip.conf
echo "extra-index-url = https://$CI_ARTIFACTORY_USER:$CI_ARTIFACTORY_TOKEN@artifactory.powerschoolcorp.com/artifactory/api/pypi/data-science-python-pypi-local/simple" >> ~/.pip/pip.conf


# add lines similar to below to copy pip.conf to the functions directory
# cp ~/.pip/pip.conf ./src/functions/snowflake-reports-handler/pip.conf