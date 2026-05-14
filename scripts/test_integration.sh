#!/bin/bash
set -e

if [ -z "$NO_TEST_COMPLETION" ]; then
  npx ts-node ./scripts/test-integration.ts

  # Bomb out if the test completion script fails
  if [ $? -ne 0 ]; then
    exit 254
  fi
fi
