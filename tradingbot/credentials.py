"""Robinhood credentials in the local .env file (local mode; the cloud uses env vars)."""

import os

from dotenv import load_dotenv


def credentials_exist(env_file_path):
    """
    Check if .env file exists and contains required credentials.
    
    Returns:
        bool: True if credentials are configured, False otherwise
    """
    # Cloud hosts provide credentials as environment variables, with no .env file
    if os.getenv('ROBINHOOD_USERNAME') and os.getenv('ROBINHOOD_PASSWORD'):
        return True
    
    if not os.path.exists(env_file_path):
        return False
    
    # Reload environment variables to get fresh values
    load_dotenv(env_file_path, override=True, interpolate=False)
    
    username = os.getenv('ROBINHOOD_USERNAME')
    password = os.getenv('ROBINHOOD_PASSWORD')
    
    return bool(username and password)


def _dotenv_quote(value):
    """
    Single-quote a value for .env. python-dotenv reads single-quoted values literally
    (no $VAR expansion); only backslash and single quote need escaping.
    """
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def save_credentials(env_file_path, username, password):
    """
    Save Robinhood credentials to .env file.
    
    Args:
        username: Robinhood username/email
        password: Robinhood password
    """
    # Owner-only permissions: this file holds your brokerage password
    fd = os.open(env_file_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        f.write(f"ROBINHOOD_USERNAME={_dotenv_quote(username)}\n")
        f.write(f"ROBINHOOD_PASSWORD={_dotenv_quote(password)}\n")
    
    # Reload environment variables
    load_dotenv(env_file_path, override=True, interpolate=False)
