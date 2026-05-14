"""
Configuration Service - Handles all configuration and secrets management.

This service consolidates all configuration-related functionality from both
report_ai_adapter.py and index.py.
"""

import json
import os
import time
from typing import Dict, Any, Optional
import botocore.session
from aws_secretsmanager_caching import SecretCache, SecretCacheConfig
from aws_lambda_powertools import Logger
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import serialization

logger = Logger()

# Module-level caches (reused across entire Lambda execution)
SECRET_CACHE_TTL_SECONDS = int(os.environ.get("PS_SECRET_CACHE_TTL_SECONDS", "900"))

_openai_config_cache: Optional[Dict[str, Any]] = None
_openai_cache_timestamp: Optional[float] = None
_ci_config_cache: Optional[Dict[str, Any]] = None
_ci_cache_timestamp: Optional[float] = None


def clear_openai_config_cache():
    """Clear the OpenAI config cache. Should be called at the start of each Lambda invocation."""
    global _openai_config_cache
    global _openai_cache_timestamp
    _openai_config_cache = None
    _openai_cache_timestamp = None


def clear_ci_config_cache():
    """Clear the CI config cache. Should be called at the start of each Lambda invocation."""
    global _ci_config_cache
    global _ci_cache_timestamp
    _ci_config_cache = None
    _ci_cache_timestamp = None


def _is_cache_valid(timestamp: Optional[float], ttl_seconds: int) -> bool:
    if timestamp is None:
        return False
    if ttl_seconds <= 0:
        return False
    return (time.time() - timestamp) < ttl_seconds


class ConfigService:
    """Centralized configuration and secrets management service."""

    def __init__(self, region: str = "us-east-1"):
        """
        Initialize the ConfigService.

        Args:
            region: AWS region for secrets manager
        """
        self.region = region
        self._session = botocore.session.get_session()
        self._sm_client = self._session.create_client(
            "secretsmanager", region_name=region
        )
        self._cache = SecretCache(config=SecretCacheConfig(), client=self._sm_client)

        # Environment variables
        self.openai_secret_name = os.environ.get("PS_OPENAI_SECRET")
        self.ci_secret_name = os.environ.get("PS_CI_SECRET")
        self.tracking_table = os.environ.get("PS_TRACKING_TABLE")
        self.staging_table = os.environ.get(
            "PS_STAGING_TABLE", "staging-table-not-configured"
        )

    def get_ci_secret(self) -> Dict[str, Any]:
        """
        Get CI configuration from AWS Secrets Manager (with caching).

        Returns:
            Dictionary containing CI configuration
        """
        global _ci_config_cache
        global _ci_cache_timestamp
        global _ci_config_cache
        global _ci_cache_timestamp

        # Return cached config if available and within TTL
        if _ci_config_cache is not None and _is_cache_valid(
            _ci_cache_timestamp, SECRET_CACHE_TTL_SECONDS
        ):
            logger.info("PERF: Reusing cached CI config (no Secrets Manager call)")
            return _ci_config_cache

        start_time = time.perf_counter()
        logger.info("PERF: Fetching CI secret from Secrets Manager")

        try:
            secret = self._cache.get_secret_string(self.ci_secret_name)
            result = json.loads(secret)

            # Cache the result
            _ci_config_cache = result
            _ci_cache_timestamp = time.time()

            elapsed_ms = (time.perf_counter() - start_time) * 1000
            logger.info(f"PERF: CI secret fetch took {elapsed_ms:.2f}ms")
            return result
        except Exception as e:
            elapsed_ms = (time.perf_counter() - start_time) * 1000
            logger.error(f"Failed to get CI secret: {e}")
            logger.info(f"PERF: CI secret fetch failed after {elapsed_ms:.2f}ms")
            raise

    def get_openai_secret(self) -> Dict[str, Any]:
        """
        Get OpenAI configuration from AWS Secrets Manager (with caching).

        Returns:
            Dictionary containing OpenAI configuration
        """
        global _openai_config_cache
        global _openai_cache_timestamp

        # Return cached config if available and within TTL
        if _openai_config_cache is not None and _is_cache_valid(
            _openai_cache_timestamp, SECRET_CACHE_TTL_SECONDS
        ):
            logger.info("PERF: Reusing cached OpenAI config (no Secrets Manager call)")
            return _openai_config_cache

        start_time = time.perf_counter()
        logger.info("PERF: Fetching OpenAI secret from Secrets Manager")

        try:
            secret = self._cache.get_secret_string(self.openai_secret_name)
            result = json.loads(secret)

            # Cache the result
            _openai_config_cache = result
            _openai_cache_timestamp = time.time()

            elapsed_ms = (time.perf_counter() - start_time) * 1000
            logger.info(f"PERF: OpenAI secret fetch took {elapsed_ms:.2f}ms")
            return result
        except Exception as e:
            elapsed_ms = (time.perf_counter() - start_time) * 1000
            logger.error(f"Failed to get OpenAI secret: {e}")
            logger.info(f"PERF: OpenAI secret fetch failed after {elapsed_ms:.2f}ms")
            raise

    def get_connection_params(self) -> Dict[str, Any]:
        """
        Get database connection parameters from CI secret.

        Returns:
            Dictionary containing Snowflake connection parameters
        """
        sf = self.get_ci_secret()
        return {
            "account": sf.get("pbfda_account"),
            "user": sf.get("User"),
            "sf_private_key": sf.get("SF_PRIVATE_KEY"),
            "sf_passphrase": sf.get("SF_PRIVATE_KEY_PASSPHRASE"),
            "role": sf.get("pbfda_role"),
            "warehouse": sf.get("pbfda_warehouse"),
            "app_db": sf.get("pbfda_app_db"),
            "app_schema": sf.get("pbfda_app_schema"),
            "product_metadata_table": sf.get("pbfda_product_metadata_table"),
            "config_table": sf.get("pbfda_config_table"),
            "pbfda_rbac_policy_assignments_table": sf.get(
                "pbfda_rbac_policy_assignments_table"
            ),
            "reporting_table": sf.get("pbfda_reporting_table"),
        }

    def process_private_key(self, private_key_str: str, passphrase_str: str) -> bytes:
        """
        Process encrypted private key with passphrase for Snowflake authentication.

        Args:
            private_key_str: Private key string (may contain escaped newlines)
            passphrase_str: Passphrase for the encrypted private key

        Returns:
            Processed private key bytes in DER format for Snowflake connector
        """
        try:
            # Replace escaped newline characters if the key was stored as a single-line string
            private_key_str_formatted = private_key_str.replace("\\n", "\n")

            # Encode the key and passphrase into bytes
            private_key_bytes = private_key_str_formatted.encode("utf-8")
            passphrase_bytes = passphrase_str.encode("utf-8")

            # Load the encrypted private key using the passphrase
            p_key = serialization.load_pem_private_key(
                private_key_bytes, password=passphrase_bytes, backend=default_backend()
            )

            # Serialize the *decrypted* key into bytes in the format
            # required by the Snowflake connector (PKCS#8, DER)
            pkb = p_key.private_bytes(
                encoding=serialization.Encoding.DER,
                format=serialization.PrivateFormat.PKCS8,
                encryption_algorithm=serialization.NoEncryption(),
            )

            logger.info(
                "Successfully processed private key for Snowflake authentication"
            )
            return pkb

        except Exception as e:
            logger.error(f"Failed to process private key: {e}")
            raise

    def get_openai_config(self) -> Dict[str, Any]:
        """
        Get OpenAI configuration with configurable keys.

        Returns:
            Dictionary containing OpenAI configuration with processed keys
        """
        config = self.get_openai_secret()

        return {
            "model_name": config.get("pbfda_model_name"),
            "apim_key": config.get("pbfda_apim_key"),
            "cf_config": config.get("pbfda_cf_config"),
            "raw_config": config,
        }

    def get_ci_config(self) -> Dict[str, Any]:
        """
        Get CI configuration with configurable keys.

        Returns:
            Dictionary containing CI configuration
        """
        return self.get_ci_secret()

    def get_table_names(self) -> Dict[str, Any]:
        """
        Get DynamoDB table names from environment variables.

        Returns:
            Dictionary containing table names
        """
        return {
            "tracking_table": self.tracking_table or "",
            "staging_table": self.staging_table or "",
        }
