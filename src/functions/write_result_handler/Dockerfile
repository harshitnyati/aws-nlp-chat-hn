FROM public.ecr.aws/lambda/python:3.9

# Copy pip.conf to install private pkgs
COPY pip.conf /root/.pip/pip.conf

COPY requirements.txt  .
RUN  pip3 install -r requirements.txt --target "${LAMBDA_TASK_ROOT}"

COPY *.py ${LAMBDA_TASK_ROOT}

CMD [ "index.handler" ]