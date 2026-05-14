import os
import json
from pbagent.logger import get_logger
from prompts import classification_prompt, chat_history_system_prompt
from pbagent.openaiFunctions import get_openai_non_streaming
# from pbagent.guardRails import data_tagging_prompt

service_name = "request_handler"
logger, logger_function, tracer, metrics = get_logger(
    service_name, os.environ["PS_METRICS_NAMESPACE"]
)
retries = 1
contentFilterCause = None


def classify_query(
    query, gpt_client, model_name, content_filter_config, sf_secret_dict
):
    def get_response(
        messages, model_name, query, content_filter_config, sf_secret_dict
    ):
        print("FINAL Messages goint to 2nd GPT CALL: ", messages)

        response_content, contentFilterCause = get_openai_non_streaming(
            gpt_client=gpt_client,
            engine=model_name,
            messages=messages,
            user_question=query,
            content_filter_config=content_filter_config,
            is_json_response=True,
            temperature=0,
        )
        return response_content

    def parse_json(json_str):
        try:
            data = json.loads(json_str)
        except json.JSONDecodeError as e:
            print("Error decoding JSON:", e)
            return None
        return data

    def check_json_format(output):
        if output.startswith("```json") and output.endswith("```"):
            return output[7:-4].strip()
        elif "```json" in output:
            return output.split("```json", 1)[-1].lstrip()
        elif output.endswith("```"):
            return output[:-3].rstrip()
        elif output.startswith("json"):
            return output[len("json") :].lstrip()
        return output

    def get_prompt(query):
        user_context_prompt = f"""
        ## Refer the Input details given below:
            **User Question:**
                <user_query> User Query: {query} </user_query>
            
        ## Instructions:    
            - REMEBER to Generate only the JSON in the response.
            - Generating any other code, text or fields is strictly prohibited.
        """

        messages = [
            {"role": "system", "content": classification_prompt},
            {"role": "user", "content": user_context_prompt},
        ]
        return messages

    messages = get_prompt(query)
    response = get_response(
        messages, model_name, query, content_filter_config, sf_secret_dict
    )
    # formatted_response = check_json_format(response)
    # print(f"Classify query formatted_response: {formatted_response}")
    # parsed_output = parse_json(response)
    return response


def refer_chat_history(
    user_question, chat_history, engine, client, content_filter_config, sf_secret_dict
):
    contentFilterCause = None
    data_tagging_prompt = """ 
        - You should **ONLY** consider the user question coming between the <user_question> </user_question>.
        - You should **ONLY** consider the chat history given between the <conversation_history> </conversation_history>.
"""

    user_context_prompt = f"""
        ## Refer the Input details given below:
            
                ##Input Format 
                    <user_question> **Question** : {user_question} </user_question>
            
            - REMEMBER to Generate only the JSON in the response.
            - Generating any other code, text or fields is strictly prohibited.
        """

    try:
        messages = [
            {"role": "system", "content": data_tagging_prompt},
            {"role": "system", "content": chat_history_system_prompt},
            chat_history,
            {"role": "user", "content": user_context_prompt},
        ]
        print("FINAL Messages goint to 1st GPT CALL: ", messages)

        response_content, contentFilterCause = get_openai_non_streaming(
            gpt_client=client,
            engine=engine,
            messages=messages,
            user_question=user_question,
            content_filter_config=content_filter_config,
            is_json_response=True,
            temperature=0,
        )
        logger.info(f"Response: {response_content}")

        return response_content, contentFilterCause

    except Exception as e:
        logger.error({"message": "GPT call failed"})
        raise e


def clean_json_string(json_string):
    # Strip leading and trailing whitespace and newlines
    if isinstance(json_string, str):
        json_string = json_string.strip()

        # Remove markdown code block notation
        if json_string.startswith("```json"):
            json_string = json_string.replace("```json\n", "")
        if json_string.endswith("```"):
            json_string = json_string.replace("\n```", "")

    return json_string
