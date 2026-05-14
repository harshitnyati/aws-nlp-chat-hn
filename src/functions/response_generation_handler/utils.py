import pytz
from datetime import datetime
import os

from pbagent.logger import get_logger

service_name = "request_handler"
logger, logger_function, tracer, metrics = get_logger(
    service_name, os.environ["PS_METRICS_NAMESPACE"]
)


def current_info():
    try:
        prompt = get_current_est_time()
        return prompt
    except Exception as e:
        logger.error(f"An error occurred to retrieve datetime : {e}")
        return ""


def get_current_est_time():
    eastern = pytz.timezone("US/Eastern")
    current_time_eastern = datetime.now(eastern)
    day = current_time_eastern.day
    if 4 <= day <= 20 or 24 <= day <= 30:
        suffix = "th"
    else:
        suffix = ["st", "nd", "rd"][day % 10 - 1]
    formatted_time = current_time_eastern.strftime(
        f"Today is %B {day}{suffix}, %Y, current time %I:%M %p (Eastern Time Zone EST)"
    )
    return formatted_time
