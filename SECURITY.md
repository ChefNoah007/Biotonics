# Security Policy

## Reporting a vulnerability
Please report vulnerabilities privately via GitHub Security Advisories ("Report a vulnerability") rather than a
public issue. We aim to respond within 7 days.

## Security design
- **Secrets** only from environment variables / `.env` (never committed); wrapped in a `Secret` type whose `repr`
  never reveals the value; API keys in URLs are redacted from logs.
- **No sensitive image logging:** image bytes are never logged; only hashes and quality metrics appear in results.
- **Privacy:** photos sent to identification engines are re-encoded without EXIF (no GPS, no camera serial).
  Photo GPS is only used for GBIF plausibility queries (rounded to ~1 km). Archived herbarium photos are stripped
  of EXIF by default.
- **SSRF protection** for image URLs: http/https only, default ports only, no credentials in URLs, DNS
  resolution with rejection of private, loopback, link-local, CGNAT, multicast and reserved addresses, the check is
  repeated on every redirect hop (max 3), content-type must be `image/*`, streamed with a hard size cap.
- **Resource limits:** max image size (default 15 MB), Pillow decompression-bomb limit, max 5 images per request,
  minimum/maximum dimensions, per-host concurrency limits and timeouts.
- **Safe deserialisation:** JSON only (no pickle) for cache and herbarium data; YAML via `yaml.safe_load`.
- **Path safety:** herbarium entry ids are validated (`^[a-z0-9-]+$`), so tool input cannot escape the
  herbarium directory.
- **Docker:** non-root user, read-only root filesystem, dropped capabilities, `no-new-privileges`, HTTP port
  bound to localhost in `docker-compose.yml`.

The streamable-HTTP transport has **no built-in authentication**. Do not expose it publicly without an
authenticating reverse proxy.
