"""Loopback-only production WSGI server for an approved HTTPS reverse proxy."""
import argparse
import ipaddress
import os


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535 or not 1 <= args.threads <= 32:
        parser.error("Port or thread count is out of range.")
    proxy = os.environ.get("PANELSIGHT_TRUSTED_PROXY", "").strip()
    if proxy:
        try:
            ipaddress.ip_address(proxy)
        except ValueError:
            parser.error("The trusted proxy must be one explicit IP address.")
    os.environ["DJANGO_SETTINGS_MODULE"] = "panelsight.production"
    from .wsgi import application
    from waitress import serve
    options = {"listen": f"127.0.0.1:{args.port}", "threads": args.threads,
               "clear_untrusted_proxy_headers": True, "max_request_body_size": 56 * 1024 * 1024}
    if proxy:
        options.update(trusted_proxy=proxy, trusted_proxy_headers={"x-forwarded-proto"})
    serve(application, **options)


if __name__ == "__main__":
    main()
