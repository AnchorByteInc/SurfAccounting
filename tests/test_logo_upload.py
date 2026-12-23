import io

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.logo import Logo
from backend.settings import MAX_LOGO_BYTES
from tests.auth_helpers import admin_headers

UPLOAD_URL = '/api/settings/upload-logo'

# A minimal PNG header; the endpoint validates the extension, not the pixels.
PNG_BYTES = b'\x89PNG\r\n\x1a\n' + b'\x00' * 32


class TestConfig(Config):
    SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    TESTING = True


@pytest.fixture
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        yield app
        db.session.rollback()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def auth_headers(client):
    return admin_headers(client)


def upload(client, auth_headers, data=PNG_BYTES, filename='logo.png', kind='app'):
    payload = {'file': (io.BytesIO(data), filename)}
    if kind is not None:
        payload['kind'] = kind
    return client.post(
        UPLOAD_URL,
        data=payload,
        headers=auth_headers,
        content_type='multipart/form-data',
    )


def logo_path(url):
    """The URL stored on the settings row, without the cache-busting version."""
    return url.split('?')[0]


class TestLogoUpload:
    def test_stores_the_image_in_the_database(self, client, auth_headers, app):
        response = upload(client, auth_headers)
        assert response.status_code == 201

        body = response.get_json()
        assert body['kind'] == 'app'
        assert body['mimetype'] == 'image/png'
        assert body['filename'] == 'logo.png'
        assert body['url'].startswith('/api/settings/logo/app?v=')

        with app.app_context():
            logo = Logo.query.filter_by(kind='app').one()
            assert logo.data == PNG_BYTES
            assert logo.mimetype == 'image/png'
            assert len(logo.checksum) == 64
            assert logo.url == body['url']

    def test_upload_requires_authentication(self, client):
        response = client.post(
            UPLOAD_URL,
            data={'file': (io.BytesIO(PNG_BYTES), 'logo.png'), 'kind': 'app'},
            content_type='multipart/form-data',
        )
        assert response.status_code == 401

    def test_kind_defaults_to_app(self, client, auth_headers, app):
        response = upload(client, auth_headers, kind=None)
        assert response.status_code == 201
        assert response.get_json()['kind'] == 'app'

    def test_rejects_unknown_kind(self, client, auth_headers, app):
        response = upload(client, auth_headers, kind='letterhead')
        assert response.status_code == 400
        assert 'Unknown logo kind' in response.get_json()['message']

        with app.app_context():
            assert Logo.query.count() == 0

    def test_rejects_missing_file_part(self, client, auth_headers):
        response = client.post(
            UPLOAD_URL,
            data={'kind': 'app'},
            headers=auth_headers,
            content_type='multipart/form-data',
        )
        assert response.status_code == 400
        assert response.get_json()['message'] == "No file part"

    def test_rejects_empty_filename(self, client, auth_headers):
        response = upload(client, auth_headers, filename='')
        assert response.status_code == 400
        assert response.get_json()['message'] == "No selected file"

    def test_rejects_unsupported_file_type(self, client, auth_headers, app):
        response = upload(client, auth_headers, filename='notes.txt')
        assert response.status_code == 400
        assert response.get_json()['message'] == "File type not allowed"

        with app.app_context():
            assert Logo.query.count() == 0

    def test_rejects_empty_file(self, client, auth_headers):
        response = upload(client, auth_headers, data=b'')
        assert response.status_code == 400
        assert response.get_json()['message'] == "The uploaded file is empty"

    def test_rejects_file_above_the_logo_limit(self, client, auth_headers, app):
        response = upload(
            client, auth_headers, data=b'\x00' * (MAX_LOGO_BYTES + 1)
        )
        assert response.status_code == 413

        with app.app_context():
            assert Logo.query.count() == 0

    def test_replacing_a_logo_overwrites_the_previous_bytes(
        self, client, auth_headers, app
    ):
        first = upload(client, auth_headers).get_json()
        second_bytes = PNG_BYTES + b'tweaked'
        second = upload(
            client, auth_headers, data=second_bytes, filename='new-logo.png'
        ).get_json()

        assert first['url'] != second['url']

        with app.app_context():
            logos = Logo.query.all()
            assert len(logos) == 1
            assert logos[0].data == second_bytes
            assert logos[0].filename == 'new-logo.png'

    def test_app_and_invoice_logos_are_independent(self, client, auth_headers, app):
        invoice_bytes = PNG_BYTES + b'invoice'
        upload(client, auth_headers, kind='app')
        upload(
            client,
            auth_headers,
            data=invoice_bytes,
            filename='invoice.png',
            kind='invoice',
        )

        with app.app_context():
            assert Logo.query.count() == 2
            app_logo = Logo.query.filter_by(kind='app').one()
            invoice_logo = Logo.query.filter_by(kind='invoice').one()
            assert app_logo.data == PNG_BYTES
            assert invoice_logo.data == invoice_bytes

    def test_does_not_need_a_writable_upload_folder(self, app):
        # Logos are stored in the database; the app must not configure (or
        # create) an uploads directory on disk.
        assert 'UPLOAD_FOLDER' not in app.config


class TestLogoDelivery:
    def test_serves_the_stored_image_without_authentication(
        self, client, auth_headers
    ):
        url = upload(client, auth_headers).get_json()['url']

        response = client.get(logo_path(url))

        assert response.status_code == 200
        assert response.data == PNG_BYTES
        assert response.mimetype == 'image/png'
        assert response.headers['Cache-Control'] == 'public, max-age=31536000, immutable'
        assert response.headers['X-Content-Type-Options'] == 'nosniff'
        assert response.headers['Content-Disposition'] == 'inline'
        # Defence in depth: even a format that turned out to be scriptable could
        # not load or run anything from this response (S-09).
        assert response.headers['Content-Security-Policy'] == "default-src 'none'; sandbox"
        assert len(response.headers['ETag']) > 0

    def test_an_svg_is_refused_outright(self, client, auth_headers, app):
        """An SVG is a scriptable document, so it is not an accepted image (S-09).

        Served inline from the application origin it would run with the session
        token in reach; the only thing that used to stop it was a CSP in one
        deployment file.
        """
        svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'

        response = upload(client, auth_headers, data=svg, filename='logo.svg')

        assert response.status_code == 400
        assert response.get_json()['message'] == "File type not allowed"
        with app.app_context():
            assert Logo.query.count() == 0

    def test_a_file_that_is_not_the_image_it_claims_to_be_is_refused(
        self, client, auth_headers, app
    ):
        """The extension is a claim by the client; the bytes are the evidence."""
        response = upload(
            client, auth_headers, data=b'<script>alert(1)</script>', filename='logo.png'
        )

        assert response.status_code == 400
        assert 'not the image' in response.get_json()['message']
        with app.app_context():
            assert Logo.query.count() == 0

    def test_revalidates_with_an_etag(self, client, auth_headers):
        url = upload(client, auth_headers).get_json()['url']
        first = client.get(logo_path(url))
        etag = first.headers['ETag']

        second = client.get(logo_path(url), headers={'If-None-Match': etag})

        assert second.status_code == 304
        assert second.data == b''

    def test_returns_404_when_no_logo_was_uploaded(self, client):
        response = client.get('/api/settings/logo/app')
        assert response.status_code == 404

        response = client.get('/api/settings/logo/invoice')
        assert response.status_code == 404

    def test_replaced_logo_is_served_under_the_new_url(
        self, client, auth_headers
    ):
        upload(client, auth_headers)
        second_bytes = PNG_BYTES + b'v2'
        new_url = upload(
            client, auth_headers, data=second_bytes
        ).get_json()['url']

        response = client.get(logo_path(new_url))

        assert response.status_code == 200
        assert response.data == second_bytes


class TestLogoOnSettings:
    def test_logo_url_round_trips_through_the_settings_endpoint(
        self, client, auth_headers
    ):
        url = upload(client, auth_headers, kind='invoice').get_json()['url']

        created = client.post(
            '/api/settings',
            json={
                "business_name": "My Business",
                "default_currency": "USD",
                "invoice_logo_url": url,
            },
            headers=auth_headers,
        )
        assert created.status_code == 201
        settings_id = created.get_json()['id']

        fetched = client.get(f'/api/settings/{settings_id}', headers=auth_headers)
        assert fetched.get_json()['invoice_logo_url'] == url

        # The URL the UI stores must fit the column it is saved in.
        assert len(url) <= 255

    def test_removing_a_logo_clears_the_settings_value(
        self, client, auth_headers
    ):
        url = upload(client, auth_headers).get_json()['url']
        created = client.post(
            '/api/settings',
            json={"business_name": "My Business", "app_logo_url": url},
            headers=auth_headers,
        )
        settings_id = created.get_json()['id']

        updated = client.put(
            f'/api/settings/{settings_id}',
            json={"app_logo_url": ""},
            headers=auth_headers,
        )
        assert updated.status_code == 200
        # A blank value clears the reference and is stored as NULL.
        assert updated.get_json()['app_logo_url'] is None

        # Clearing the reference does not delete the stored image, so the
        # endpoint keeps serving it until a new upload replaces it.
        assert client.get(logo_path(url)).status_code == 200

        # ...and the settings row can be read back with the logo in place.
        with_again = client.put(
            f'/api/settings/{settings_id}',
            json={"app_logo_url": url},
            headers=auth_headers,
        )
        assert with_again.get_json()['app_logo_url'] == url
