#!/bin/bash
export SRCCLR_USE_VIRTUALENV=false
export DISABLE_FIPS=true
# srcclr scan $SRCCLR_BASEDIR --allow-dirty --debug --recursive

curl -sSL https://download.sourceclear.com/ci.sh | sh -s -- scan --allow-dirty --debug --recursive