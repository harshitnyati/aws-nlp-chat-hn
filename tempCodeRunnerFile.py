import pandas as pd

# Create the DataFrame
all_data = {
    "STUDENTSCHEDULE": pd.DataFrame(
        [
            {
                "STUDENTDCID": [123],
                "CN": ["Math", "Science"],
                "DL": ["invalid_date", "2023-01-01"],
            }
        ]
    )
}
print(all_data["STUDENTSCHEDULE"])
