def get_config() -> dict:
    # The report is kept like store-for-report's links (id and name), so it travels with a
    # workflow export. Sending the files is the job of the send-mail step.
    return {"linked_reports": [], "create_pdf": True, "create_csv": False}
