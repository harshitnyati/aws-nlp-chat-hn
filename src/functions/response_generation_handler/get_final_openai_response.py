import os
import json
import boto3

from pbagent.logger import get_logger
from pbagent.openaiFunctions import get_openai_streaming, get_openai_non_streaming

from final_prompts import (
    rag_system_prompt,
    cross_domain_intro_prompt,
    common_guard_rail_prompts,
    cross_domain_output_format_prompt,
    cross_domain_rag_instructions,
    safety_instructions,
    intro_prompt,
    attendance_prompt,
    assignment_prompt,
    grades_prompt,
    fees_prompt,
    schedule_prompt,
    staying_on_topic_prompt,
    generic_prompt,
    suggestions_prompt,
    prompt_final_response_formatting,
)
from utils import current_info

service_name = "response_generation_handler"
logger, logger_function, tracer, metrics = get_logger(
    service_name, os.environ["PS_METRICS_NAMESPACE"]
)
retries = 1
contentFilterCause = None
grade_domains = ["STANDARDGRADES", "CURRENTGRADES", "FINALMARKS"]
attendance_domains = ["DAILYATTENDANCE", "MEETINGATTENDANCE"]
fee_domains = ["SCHOOLFEE", "MEALFEE"]
schedule_domains = ["STUDENTSCHEDULE"]


def prepare_non_rag_prompts(domains):
    nonrag_prompt = intro_prompt + "\n\n" + suggestions_prompt
    if domains:
        for domain in domains:
            if domain in grade_domains:
                if grades_prompt not in nonrag_prompt:
                    nonrag_prompt += "\n\n" + grades_prompt
            if domain in attendance_domains:
                if attendance_prompt not in nonrag_prompt:
                    nonrag_prompt += "\n\n" + attendance_prompt

            if domain == "ASSIGNMENTSCORE":
                if assignment_prompt not in nonrag_prompt:
                    nonrag_prompt += "\n\n" + assignment_prompt

            if domain in fee_domains:
                if fees_prompt not in nonrag_prompt:
                    nonrag_prompt += "\n\n" + fees_prompt

            if domain in schedule_domains:
                if schedule_prompt not in nonrag_prompt:
                    nonrag_prompt += "\n\n" + schedule_prompt

    return nonrag_prompt


def prepare_prompt_messages(
    user_question,
    user_question_type,
    rag_data=None,
    student_details_dict=None,
    non_rag_data=None,
    column_names=None,
    query=None,
    attribute_metadata=None,
    categorical_info=None,
    domains=None,
    available_data=None,
    currency=None,
    bulletin_data=None,
    persona=None,
):
    current_info_date = current_info()

    rag_userContextPrompt = f"""
                        ## Instructions:
                            - You are a helpful assistant who is an expert in extracting information from the retrieved context to answer the user question.
                            - Do not use your internal knowledge as true source to answer any question. Always use the provided `context`.
                            - If you are exactly sure and confident that the question is out of scope with respect to context, reply by saying you don't know. But do not generate any answer on your own.
                            - Answer the question based on the information extracted from retrieved context.
                            - Your primary goal is to be friendly and professional while ensuring values and safety.
                            - Do not start the answer saying ```Based on the provided context```
                            - Always stick to english language, do not respond in any other language.

                        Context: {rag_data}
                        """

    bulletin_context_prompt = f"""
                        ## Instructions:
                            - You are a helpful assistant who is an expert in extracting information from the retrieved context to answer the user question.
                            - Strictly remember that the field "NAME" is title of the bulletin and "BODY" is the actual content of the bulletin and refer this fields accordingly to answer the user question.
                            - Remember to always refer to the contents of "BODY" field as "content", and "NAME" field as "title" while generating the response. Never use the names "NAME" or "BODY" when generating the response.
                            - Remember to indicate the START DATE and END DATE of each bulletin when generating the response.
                            - When generating the response for multiple school bulletin items in the context, strictly ensure to include information for each bulletin item provided.
                            - Format your response in a readable structure by using new lines, numbered lists & bulletin lists.
                            - Strictly remember that the context provided to you is already filtered based on the user question and each of the bulletin items provided is relevent to the user question.
                            - Therefore, always include information about all the bulletin items provided in the Context when generating the response.
                            - Do not use your internal knowledge as true source to answer any question. Always use the provided `context`.
                            - If you are exactly sure and confident that the question is out of scope with respect to context, reply by saying you don't know. But do not generate any answer on your own.
                            - Answer the question based on the information extracted from retrieved context.
                            - Your primary goal is to be friendly and professional while ensuring values and safety.
                            - Do not start the answer saying ```Based on the provided context```
                            - Always stick to english language, do not respond in any other language.

                        Context: {bulletin_data}
                        """

    user_question_prompt = f"""
                        ## The question asked by user is as below:

                        **User Question**: {user_question}
                        """

    non_rag_user_query_prompt = f"""
    ## Instructions:
        - Provide a friendly and professional response to the user's question, based on the information extracted from the dataset.
        - Do not use your internal knowledge as true source to answer any user query. Always use the provided inputs.
        - Answer the question based on the information extracted from retrieved context.
        - Your primary goal is to be friendly and professional while ensuring values and safety.
        - Do not start the answer saying ```Based on the provided context```

        <student_info> Final Result :{non_rag_data} </student_info>
        <domains> Identified Domains: {domains} </domains>
        <column_name> Column Names: {column_names} </column_name>
        <pandas_query> Pandas Query: {query} </pandas_query>
        <attribute_info> Attribute Metadata : {attribute_metadata} </attribute_info>
        <domain_category> Unique Categorical Information : {categorical_info} </domain_category>
        <student_details> Student Details : {student_details_dict} </student_details>
        <valid_data> Other Valid Courses & Terms per domain : {available_data} </valid_data>
        <currency> Currency : {currency} </currency>
        <persona> persona : {persona} </persona>
        """

    if user_question_type == "rag" or user_question_type == "search_bulletin":
        system_prompts = [
            {"role": "system", "content": common_guard_rail_prompts},
            {"role": "system", "content": rag_system_prompt},
            {"role": "system", "content": safety_instructions},
            {"role": "system", "content": rag_userContextPrompt},
        ]
        if user_question_type == "search_bulletin":
            system_prompts.append(
                {
                    "role": "system",
                    "content": """\n\nNOTE: 
                        - The bulletin name will be provided in the begining of each chunk as '<BULLETIN_NAME>: Example Bulletin Name'.
                        - Therefore, whenever you have to use the bulletin name to generate the response, always refer to the bulletin name provided in the context which comes after the '<BULLETIN_NAME>:'.
                        """,
                }
            )

        user_prompts = [{"role": "user", "content": user_question_prompt}]
        messages = system_prompts + user_prompts

    elif user_question_type == "non_rag":
        non_rag_prompt = prepare_non_rag_prompts(domains)
        system_prompts = [
            {"role": "system", "content": safety_instructions},
            {"role": "system", "content": prompt_final_response_formatting},
            {
                "role": "system",
                "content": current_info_date + "\n\n" + non_rag_prompt,
            },
            {"role": "system", "content": non_rag_user_query_prompt},
        ]
        user_prompts = [
            {
                "role": "user",
                "content": f"<user_query> User Query: {user_question} </user_query>",
            },
        ]
        messages = system_prompts + user_prompts

    elif user_question_type == "school_bulletin":
        system_prompts = [
            {"role": "system", "content": common_guard_rail_prompts},
            {"role": "system", "content": rag_system_prompt},
            {"role": "system", "content": safety_instructions},
            {"role": "system", "content": bulletin_context_prompt},
        ]
        user_prompts = [{"role": "user", "content": user_question_prompt}]
        messages = system_prompts + user_prompts

    elif user_question_type == "cross_domain":
        non_rag_prompt = prepare_non_rag_prompts(domains)
        system_prompts = [
            {"role": "system", "content": common_guard_rail_prompts},
            {"role": "system", "content": cross_domain_intro_prompt},
            {"role": "system", "content": cross_domain_output_format_prompt},
            {"role": "system", "content": cross_domain_rag_instructions},
            {"role": "system", "content": current_info_date},
            {"role": "system", "content": non_rag_prompt},
            {"role": "system", "content": safety_instructions},
            {"role": "system", "content": rag_userContextPrompt},
            {"role": "system", "content": non_rag_user_query_prompt},
        ]
        user_prompts = [
            {"role": "user", "content": user_question_prompt},
        ]
        messages = system_prompts + user_prompts

    elif user_question_type == "":
        system_prompts = [
            {"role": "system", "content": common_guard_rail_prompts},
            {"role": "system", "content": safety_instructions},
            {"role": "system", "content": staying_on_topic_prompt},
            {"role": "system", "content": generic_prompt},
        ]
        user_prompts = [
            {
                "role": "user",
                "content": f"<user_query> User Query: {user_question} </user_query>",
            },
        ]
        messages = system_prompts + user_prompts

    return messages


def get_openai_response(
    messages,
    gpt_client,
    dynamo_client,
    dynamo_record,
    model_name,
    PS_TRACKING_TABLE,
    user_question,
    content_filter_config,
    sf_secret_dict,
):
    for attempt in range(retries):
        try:
            body = json.loads(dynamo_record["request"]["S"])
            streaming = (
                body["streaming"]
                if ("request" in dynamo_record and "streaming" in body)
                else False
            )
            logger.info("Streaming check: %s", streaming)

            callbackUrl = (
                dynamo_record["callbackUrl"]["S"]
                if "callbackUrl" in dynamo_record
                else None
            )
            connectionId = (
                dynamo_record["connectionId"]["S"]
                if "connectionId" in dynamo_record
                else None
            )
            temperature = 0.4
            logger.info(
                json.dumps(
                    {
                        "message": "callbackUrl",
                        "callbackUrl": callbackUrl,
                        "connectionId": connectionId,
                    },
                    default=str,
                )
            )

            if callbackUrl:
                apig_management_client = boto3.client(
                    "apigatewaymanagementapi", endpoint_url=callbackUrl
                )
            else:
                apig_management_client = None

            if streaming:
                logger.info("Streaming is enabled")
                response_content, contentFilterCause = get_openai_streaming(
                    gpt_client=gpt_client,
                    engine=model_name,
                    messages=messages,
                    dynamodb_record=dynamo_record,
                    apig_management_client=apig_management_client,
                    connectionId=connectionId,
                    dynamo_client=dynamo_client,
                    PS_TRACKING_TABLE=PS_TRACKING_TABLE,
                    user_question=user_question,
                    content_filter_config=content_filter_config,
                    is_json_response=True,
                    temperature=temperature,
                )

            else:
                logger.info("Streaming is not enabled")
                response_content, contentFilterCause = get_openai_non_streaming(
                    gpt_client=gpt_client,
                    engine=model_name,
                    messages=messages,
                    user_question=user_question,
                    content_filter_config=content_filter_config,
                    is_json_response=True,
                    temperature=temperature,
                )

        except Exception as err:
            logger.error(
                json.dumps(
                    {"message": "Error occurred!!", "error": str(err)}, default=str
                )
            )
            raise err

        logger.info(
            {
                "message": "GPT call successfully completed",
                "response": json.dumps(response_content, default=str),
            }
        )
        break
    return response_content, contentFilterCause
