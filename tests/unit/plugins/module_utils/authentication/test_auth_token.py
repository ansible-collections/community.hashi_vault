# -*- coding: utf-8 -*-
# Copyright (c) 2021 Brian Scholer (@briantist)
# GNU General Public License v3.0+ (see LICENSES/GPL-3.0-or-later.txt or https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import (absolute_import, division, print_function)
__metaclass__ = type

import os
import pytest

from ......tests.unit.compat import mock

import hvac

from ......plugins.module_utils._auth_method_token import (
    HashiVaultAuthMethodToken,
)

from ......plugins.module_utils._hashi_vault_common import (
    HashiVaultAuthMethodBase,
    HashiVaultValueError,
)


@pytest.fixture
def option_dict():
    return {
        'auth_method': 'fake',
        'token': None,
        'token_path': None,
        'token_file': '.vault-token',
        'token_helper': None,
        'token_validate': True,
        'url': None,
    }


@pytest.fixture
def token():
    return 'opaque'


@pytest.fixture
def auth_token(adapter, warner, deprecator):
    return HashiVaultAuthMethodToken(adapter, warner, deprecator)


@pytest.fixture(params=['lookup-self_with_meta.json', 'lookup-self_without_meta.json'])
def lookup_self_response(fixture_loader, request):
    return fixture_loader(request.param)


@pytest.fixture
def token_file_path(fixture_loader):
    return fixture_loader('vault-token', parse='path')


@pytest.fixture
def token_file_content(fixture_loader):
    return fixture_loader('vault-token', parse='raw').strip()


@pytest.fixture
def token_helper(tmp_path):
    def _token_helper(script, executable=True):
        helper = tmp_path / 'token-helper'
        helper.write_text('#!/bin/sh\n%s\n' % script)
        helper.chmod(0o755 if executable else 0o644)

        return str(helper)

    return _token_helper


@pytest.fixture(params=[hvac.exceptions.InvalidRequest(), hvac.exceptions.Forbidden(), hvac.exceptions.InvalidPath()])
def validation_failure(request):
    return request.param


class TestAuthToken(object):

    def test_auth_token_is_auth_method_base(self, auth_token):
        assert isinstance(auth_token, HashiVaultAuthMethodToken)
        assert issubclass(HashiVaultAuthMethodToken, HashiVaultAuthMethodBase)

    def test_simulate_login_response(self, auth_token, token):
        response = auth_token._simulate_login_response(token)
        expected = {
            'auth': {
                'client_token': token
            }
        }

        assert response == expected

    def test_simulate_login_response_with_lookup(self, auth_token, token, lookup_self_response):
        response = auth_token._simulate_login_response(token, lookup_self_response)

        assert 'auth' in response
        assert response['auth']['client_token'] == token

        if 'meta' not in lookup_self_response['data']:
            return
        assert 'meta' not in response['auth']
        assert lookup_self_response['data']['meta'] == response['auth']['metadata']

    def test_auth_token_validate_direct(self, auth_token, adapter, token):
        adapter.set_option('token', token)

        auth_token.validate()

        assert adapter.get_option('token') == token

    def test_auth_token_validate_by_path(self, auth_token, adapter, token_file_path, token_file_content):
        head, tail = os.path.split(token_file_path)
        adapter.set_option('token_path', head)
        adapter.set_option('token_file', tail)

        auth_token.validate()

        assert adapter.get_option('token') == token_file_content

    def test_auth_token_validate_by_helper(self, auth_token, adapter, token, token_helper):
        # the token is surrounded by whitespace to ensure it gets stripped
        adapter.set_option('token_helper', token_helper('[ "$#" = 1 ] && [ "$1" = get ] && echo "  %s  "' % token))

        auth_token.validate()

        assert adapter.get_option('token') == token

    def test_auth_token_validate_direct_over_helper(self, auth_token, adapter, token, token_helper):
        adapter.set_options(token=token, token_helper=token_helper('echo from-helper'))

        with mock.patch('subprocess.run') as run:
            auth_token.validate()

        run.assert_not_called()
        assert adapter.get_option('token') == token

    def test_auth_token_validate_helper_over_path(self, auth_token, adapter, token, token_helper, token_file_path):
        head, tail = os.path.split(token_file_path)
        adapter.set_options(token_path=head, token_file=tail, token_helper=token_helper('echo %s' % token))

        auth_token.validate()

        assert adapter.get_option('token') == token

    @pytest.mark.parametrize('url', ['https://vault.example.com:8200', None])
    def test_auth_token_validate_helper_vault_addr(self, auth_token, adapter, token_helper, url):
        adapter.set_options(url=url, token_helper=token_helper('echo "${VAULT_ADDR}"'))

        # when the url option is not set, the environment is passed through untouched
        with mock.patch.dict(os.environ, {'VAULT_ADDR': 'https://env.example.com:8200'}):
            auth_token.validate()

        assert adapter.get_option('token') == (url or 'https://env.example.com:8200')

    def test_auth_token_validate_helper_environment(self, auth_token, adapter, token, token_helper):
        adapter.set_option('token_helper', token_helper('[ "${_TEST_TOKEN_HELPER_VAR}" = value ] && echo %s' % token))

        with mock.patch.dict(os.environ, {'_TEST_TOKEN_HELPER_VAR': 'value'}):
            auth_token.validate()

        assert adapter.get_option('token') == token

    def test_auth_token_validate_helper_failure(self, auth_token, adapter, token_helper):
        adapter.set_option('token_helper', token_helper('echo out; echo "some error" >&2; exit 3'))

        with pytest.raises(HashiVaultValueError, match=r"The Vault token helper '[^']+' failed with exit code 3: some error"):
            auth_token.validate()

        assert adapter.get_option('token') is None

    @pytest.mark.parametrize('script', ['', 'echo', 'echo "   "', 'echo token >&2'])
    def test_auth_token_validate_helper_no_token(self, auth_token, adapter, token_helper, script):
        adapter.set_option('token_helper', token_helper(script))

        with pytest.raises(HashiVaultValueError, match=r"The Vault token helper '[^']+' did not return a token\."):
            auth_token.validate()

    def test_auth_token_validate_helper_missing(self, auth_token, adapter, tmp_path):
        adapter.set_option('token_helper', str(tmp_path / '__fake_no_helper'))

        with pytest.raises(HashiVaultValueError, match=r"The Vault token helper '[^']+' could not be executed: "):
            auth_token.validate()

    def test_auth_token_validate_helper_not_executable(self, auth_token, adapter, token_helper):
        adapter.set_option('token_helper', token_helper('echo token', executable=False))

        with pytest.raises(HashiVaultValueError, match=r"The Vault token helper '[^']+' could not be executed: "):
            auth_token.validate()

    def test_auth_token_validate_helper_failure_no_fallback(self, auth_token, adapter, token_helper, token_file_path):
        # a failing helper must not silently fall back to the token file
        head, tail = os.path.split(token_file_path)
        adapter.set_options(token_path=head, token_file=tail, token_helper=token_helper('exit 1'))

        with pytest.raises(HashiVaultValueError, match=r"The Vault token helper '[^']+' failed with exit code 1"):
            auth_token.validate()

    @pytest.mark.parametrize('opt_patch', [
        {},
        {'token_path': '/tmp', 'token_file': '__fake_no_file'},
    ])
    def test_auth_token_validate_xfailures(self, auth_token, adapter, opt_patch):
        adapter.set_options(**opt_patch)

        with pytest.raises(HashiVaultValueError, match=r'No Vault Token specified or discovered'):
            auth_token.validate()

    def test_auth_token_file_is_directory(self, auth_token, adapter, tmp_path):
        # ensure that a token_file that exists but is a directory is treated the same as it not being found
        # see also: https://github.com/ansible-collections/community.hashi_vault/issues/152
        adapter.set_options(token_path=str(tmp_path.parent), token_file=str(tmp_path))

        with pytest.raises(HashiVaultValueError, match=r"The Vault token file '[^']+' was found but is not a file."):
            auth_token.validate()

    @pytest.mark.parametrize('use_token', [True, False], ids=lambda x: 'use_token=%s' % x)
    @pytest.mark.parametrize('lookup_self', [True, False], ids=lambda x: 'lookup_self=%s' % x)
    @pytest.mark.parametrize('token_validate', [True, False], ids=lambda x: 'token_validate=%s' % x)
    def test_auth_token_authenticate(self, auth_token, client, adapter, token, use_token, token_validate, lookup_self, lookup_self_response):
        adapter.set_option('token', token)
        adapter.set_option('token_validate', token_validate)

        expected_lookup_value = lookup_self_response if use_token and (lookup_self or token_validate) else None

        with mock.patch.object(auth_token, '_simulate_login_response', wraps=auth_token._simulate_login_response) as sim_login:
            with mock.patch.object(client.auth.token, 'lookup_self', return_value=lookup_self_response):
                response = auth_token.authenticate(client, use_token=use_token, lookup_self=lookup_self)

            sim_login.assert_called_once_with(token, expected_lookup_value)

        assert response['auth']['client_token'] == token
        assert (client.token == token) is use_token

    def test_auth_token_authenticate_success_on_no_validate(self, auth_token, adapter, client, token, validation_failure):
        adapter.set_option('token', token)
        adapter.set_option('token_validate', False)

        raiser = mock.Mock()
        raiser.side_effect = validation_failure

        with mock.patch.object(auth_token, '_simulate_login_response', wraps=auth_token._simulate_login_response) as sim_login:
            with mock.patch.object(client.auth.token, 'lookup_self', raiser):
                response = auth_token.authenticate(client, use_token=True, lookup_self=True)

            sim_login.assert_called_once_with(token, None)

        assert response['auth']['client_token'] == token
        assert client.token == token

    def test_auth_token_authenticate_failed_validation(self, auth_token, adapter, client, token, validation_failure):
        adapter.set_option('token', token)
        adapter.set_option('token_validate', True)

        raiser = mock.Mock()
        raiser.side_effect = validation_failure

        with pytest.raises(HashiVaultValueError, match=r'Invalid Vault Token Specified'):
            with mock.patch.object(client.auth.token, 'lookup_self', raiser):
                auth_token.authenticate(client, use_token=True, lookup_self=False)

    @pytest.mark.parametrize('exc', [AttributeError, NotImplementedError])
    def test_auth_token_authenticate_old_lookup_self(self, auth_token, adapter, client, token, exc):
        adapter.set_option('token', token)

        with mock.patch.object(client, 'lookup_token') as legacy_lookup:
            with mock.patch.object(client.auth.token, 'lookup_self', side_effect=exc) as lookup:
                auth_token.authenticate(client, use_token=True, lookup_self=True)

                legacy_lookup.assert_called_once_with()
                lookup.assert_called_once_with()
