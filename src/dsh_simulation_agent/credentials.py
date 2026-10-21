"""Explicit environment-only preview credentials. No implicit Credential Manager reads."""
import os

def load_into_environment(connection_file):
    return bool(os.environ.get('DSH_FLUENT_API_KEY', '').strip())
