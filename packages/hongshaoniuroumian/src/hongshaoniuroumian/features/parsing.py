"""OpenSSH syslog parsing: split raw lines before Drain3, restore templates before embedding."""

import re

SYSLOG_REGEX = re.compile(
    r"^(?P<timestamp>"
    r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
    r"\s+\d{1,2}\s+\d{2}:\d{2}:\d{2}"
    r")\s+"
    r"(?P<host>\S+)\s+"
    r"(?P<process>[\w-]+)"
    r"\[(?P<pid>\d+)\]:\s+"
    r"(?P<message>.*)$"
)

# hostname is technically variable, but should really only ever be tested on same system anyways
# technically would be an anomaly if hostname changed, but that example doesnt exist
SSH_PREFIX = "<TIMESTAMP> hostname sshd[<PID>]:"

# Phrases rewritten before Drain3 so it treats them as one token, and restored afterwards.
SSH_MAPPING: dict[str, str] = {
    "Bye Bye": "ByeBye",
}
SSH_BACKMAP = {v: k for k, v in SSH_MAPPING.items()}


def get_logs(path: str) -> list[str]:
    """Non-empty lines of a log file, without line endings."""
    logs = []
    with open(path, "r") as logfile:
        for line in logfile:
            clean = line.rstrip("\r\n")
            if clean:
                logs.append(clean)
    return logs


def preprocess(line: str) -> dict:
    """Split a raw sshd syslog line into its message and parameters (timestamp, PID).

    Lines that don't match the syslog format are passed through whole, with no parameters.
    """
    for k, v in SSH_MAPPING.items():
        line = line.replace(k, v)

    match = SYSLOG_REGEX.match(line)
    if not match:
        return {"message": line, "parameters": []}

    fields = match.groupdict()
    fields["parameters"] = [fields["timestamp"], fields["pid"]]
    return fields


def postprocess(template: str) -> str:
    """Turn a Drain3 template back into a full log line shape for BERT to embed."""
    for k, v in SSH_BACKMAP.items():
        template = template.replace(k, v)
    return SSH_PREFIX + template
