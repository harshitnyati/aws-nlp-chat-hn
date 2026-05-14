FROM public.ecr.aws/lambda/python:3.9

COPY pip.conf /root/.pip/pip.conf

COPY requirements.txt  .
RUN  pip3 install -r requirements.txt --target "${LAMBDA_TASK_ROOT}"

COPY *.py ${LAMBDA_TASK_ROOT}
COPY services ${LAMBDA_TASK_ROOT}/services

CMD [ "index.handler" ]