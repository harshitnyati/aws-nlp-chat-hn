#!/bin/bash
set -e

echo "start of npmi.sh - which node"

which node
npm ci
# cd ui && npm ci && cd ..

# if [ ! -d "node_modules/@ps-refarch" ]
# then
#     npm ci
# fi
# if [ ! -d "ui/node_modules/@ps-refarch-ux" ]
# then
#     cd ui && npm ci && cd ..
# fi

echo "end of npmi.sh"