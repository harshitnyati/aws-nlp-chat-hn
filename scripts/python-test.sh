#!/bin/bash

set -e

pip install -r requirements-unittest.txt
# Choose one of the following commands to run the tests
# Use this command when running through the pipeline or to run locally as the pipeline runs

coverage run -m pytest -vv test/lib/*.py -vv --disable-pytest-warnings --show-capture=no
coverage report -m --omit='test/**/*.py'

# # Get HTML report 
# python -m coverage html --omit='test/**/*.py'

## Open HTML report in browser
# open htmlcov/index.html

# Use this command when running locally and debugging the tests
# python -m pytest test/lib/*.py -vv --disable-pytest-warnings --show-capture=stdout

# Use this command when running locally and checking the level of code coverage
# python -m pytest test/lib/*.py -vv --disable-pytest-warnings --show-capture=no --cov-report term-missing --cov=src/functions