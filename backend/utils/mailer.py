import base64
import urllib.parse
import urllib.request

from flask import current_app

#: The boundary that separates the parts of a multipart request. A form body is
#: plain bytes on the wire, so the only thing separating a text field from an
#: attachment is a line the payload does not itself contain; this one is long and
#: specific enough that a document would have to try.
MULTIPART_BOUNDARY = 'SurfAccountingMailBoundary9f2c4d6e8a1b'


def is_configured():
    """Whether Mailgun is set up in this deployment.

    A caller that has to tell "delivery is not configured" apart from "the
    provider refused it" asks here. `send_email` answers False for both, which is
    the right answer for a password reset link nobody is waiting on, but not for a
    person who just pressed "e-mail this invoice".
    """
    return bool(
        current_app.config.get('MAILGUN_URL')
        and current_app.config.get('MAILGUN_KEY')
        and current_app.config.get('MAILGUN_SEND_FROM_ADDRESS')
    )


def send_email(to, subject, text, html=None, attachments=None):
    """
    Sends an email using Mailgun API via urllib.request.

    `attachments` is a list of `(filename, mimetype, bytes)` tuples — one part per
    file, as Mailgun expects. Without any, the body stays the urlencoded form it
    always was, so the callers that send a bare sentence (a password reset link)
    are unaffected.
    """
    mailgun_url = current_app.config.get('MAILGUN_URL')
    from_address = current_app.config.get('MAILGUN_SEND_FROM_ADDRESS')

    if not is_configured():
        current_app.logger.warning("Mailgun configuration missing, skipping email sending.")
        # In development/test if not configured, we still want to know it was triggered
        if current_app.debug:
            current_app.logger.debug(f"DEBUG: Email would be sent to {to}")
            current_app.logger.debug(f"Subject: {subject}")
            current_app.logger.debug(f"Text: {text}")
        return False

    data = {
        'from': from_address,
        'to': to,
        'subject': subject,
        'text': text
    }
    if html:
        data['html'] = html

    if attachments:
        payload, content_type = _multipart_body(data, attachments)
    else:
        payload = urllib.parse.urlencode(data).encode('utf-8')
        content_type = 'application/x-www-form-urlencoded'

    # Mailgun uses 'api' as the username for Basic Auth
    auth_str = f"api:{current_app.config.get('MAILGUN_KEY')}"
    auth_b64 = base64.b64encode(auth_str.encode('utf-8')).decode('utf-8')

    req = urllib.request.Request(mailgun_url, data=payload, method='POST')
    req.add_header('Authorization', f'Basic {auth_b64}')
    req.add_header('Content-Type', content_type)

    try:
        # A blocking send with no timeout stalls the request thread that made it
        # for as long as the mail provider feels like taking.
        with urllib.request.urlopen(
            req, timeout=current_app.config.get('MAILGUN_TIMEOUT', 10)
        ) as response:
            status = response.getcode()
            if 200 <= status < 300:
                current_app.logger.info(f"Email sent to {to} successfully.")
                return True
            else:
                current_app.logger.error(f"Failed to send email to {to}. Status: {status}")
                return False
    except Exception as e:
        current_app.logger.error(f"Error sending email to {to}: {e!s}")
        return False


def _multipart_body(fields, attachments):
    """A `multipart/form-data` body and its content type.

    Written out by hand: `urllib` has no multipart encoder, and the alternative —
    building a MIME message with the `email` package — produces a mail message,
    not the form Mailgun's API parses.
    """
    chunks = []
    for name, value in fields.items():
        chunks.append(
            (
                f'--{MULTIPART_BOUNDARY}\r\n'
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
                f'{value}\r\n'
            ).encode()
        )

    for filename, mimetype, data in attachments:
        chunks.append(
            (
                f'--{MULTIPART_BOUNDARY}\r\n'
                f'Content-Disposition: form-data; name="attachment"; '
                f'filename="{_header_safe(filename)}"\r\n'
                f'Content-Type: {_header_safe(mimetype)}\r\n\r\n'
            ).encode()
        )
        chunks.append(data)
        chunks.append(b'\r\n')

    chunks.append(f'--{MULTIPART_BOUNDARY}--\r\n'.encode())
    return b''.join(chunks), f'multipart/form-data; boundary={MULTIPART_BOUNDARY}'


def _header_safe(value):
    """A value that cannot break out of the header line it is written into."""
    return (
        str(value)
        .replace('\\', '_')
        .replace('"', '_')
        .replace('\r', ' ')
        .replace('\n', ' ')
    )
