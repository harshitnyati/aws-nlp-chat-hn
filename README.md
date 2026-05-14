# Agent Quick Start Template

1. Overview

   -Power Buddy agents quick start template is a template for creating a new agent for Power Buddy. This template is a starting point for creating a new agent for Power Buddy. It includes the basic structure of the agent and the necessary files to get started.

2. Prerequisites
3. Installation

# Instructions to RUN Unit-test from local

1. As most of the code used is from `ds-commons`, setup to run unit-tests should be according to that:

   - Get the jfrog token

## Using Private Pip Package Locally

### Mac Setup

          - Create `~/.pip/pip.conf`

          ```bash
          mkdir -p ~/.pip && vim ~/.pip/pip.conf
          ```

### Windows Setup

          - Create `%APPDATA%\pip\pip.ini`

          ```bat
          mkdir %APPDATA%\pip && notepad %APPDATA%\pip\pip.ini
          ```

### Configuration File Contents

          - Add the following content to the file created above:

          ```toml
          [global]
          extra-index-url = https://<CI_ARTIFACTORY_USER>:<CI_ARTIFACTORY_CREDENTIALS>@artifactory.powerschoolcorp.com/artifactory/api/pypi/data-science-python-pypi-local/simple
          ```

          - Get the `<CI_ARTIFACTORY_USER>` and `<CI_ARTIFACTORY_CREDENTIALS>` from [Jfrog data-science-python-pypi-local Repo](https://artifactory.powerschoolcorp.com/ui/repos/tree/General/data-science-python-pypi-local) **Set Me Up** section
          - Now, `pip install <pkg>` will work for private packages as well

      - Ensure that the new package is listed in both `requirements-unittest.txt` and all handlers - `requirements.txt` for testing and deployment to function correctly.

2. Steps to run test cases locally:

### To run python unit-tests

    - Run below command from local terminal. Before running the below command, please make sure to be in repo folder

      ```
      . ./scripts/python-test.sh
      ```

### Tips for easy writing of unit-tests

    - To enable logger while running unit tests locally, edit the `python run` command from python-test.sh file like below

      ```
      python -m pytest test/lib/*.py -vv --disable-pytest-warnings --show-capture=stdout
      ```

    - To see code coverage with lines not covered after writing unit tests

      ```
      python -m pytest test/lib/*.py -vv --disable-pytest-warnings --show-capture=no --cov-report term-missing --cov=src/functions
      ```

## Configure pre-commit hook

- Install pre-commit on your local machine:

```bash
pip install pre-commit
```

- Install git hooks:

```bash
pre-commit install
```

- Now, pre-commit will run automatically on git commit.
- The pre-commit hook will not let you commit changes unless all the checks pass, so fix any changes required as per the logs.
- To disable pre-commit for certain commit, append the commit command with `--no-verify`.

```bash
git commit -m "Some comments" --no-verify
```
