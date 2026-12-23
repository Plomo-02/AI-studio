"""Keep recognized URL credentials out of public configuration snapshots."""

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

REDACTED = "REPLACE_WITH_SECRET"
_SENSITIVE_KEYS = {
    "token", "apikey", "key", "accesstoken", "refreshtoken", "auth", "authorization",
    "secret", "clientsecret", "password", "signature", "sig", "credential",
    "xamzcredential", "xamzsignature", "xamzsecuritytoken", "xgoogcredential", "xgoogsignature",
}


def _credential_key(key: str) -> str:
    return key.casefold().replace("-", "").replace("_", "")


def _is_credential(key: str) -> bool:
    normalized = _credential_key(key)
    return normalized in _SENSITIVE_KEYS or normalized.endswith(("apikey", "token", "secret", "password"))


def url_secrets(url: str) -> tuple[str, ...]:
    return tuple(value for key, value in parse_qsl(urlsplit(url).query) if _is_credential(key) and value)


def public_url(url: str) -> str:
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    authority = parts.netloc.rsplit("@", 1)[-1]
    query = parts.query
    if url_secrets(url):
        query = urlencode([
            (key, REDACTED if _is_credential(key) and value else value)
            for key, value in parse_qsl(query, keep_blank_values=True)
        ])
    return urlunsplit((parts.scheme, authority, parts.path, query, ""))


def restore_url_credentials(url: str, workspace_url: str = "") -> str:
    if REDACTED not in url_secrets(url):
        return url
    if url == public_url(workspace_url):
        return workspace_url
    values = {}
    for key, value in parse_qsl(urlsplit(workspace_url).query):
        if _is_credential(key) and value != REDACTED:
            values.setdefault(_credential_key(key), []).append(value)
    parts = urlsplit(url)
    query = []
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        if _is_credential(key) and value == REDACTED:
            candidates = values.get(_credential_key(key), [])
            if not candidates:
                from raglab.i18n import tr

                raise ValueError(
                    tr(
                        "Credenziale URL mancante nella risorsa HTTP del workspace",
                        "Missing URL credential in the workspace HTTP resource",
                    )
                )
            value = candidates.pop(0)
        query.append((key, value))
    return urlunsplit(parts._replace(query=urlencode(query)))
