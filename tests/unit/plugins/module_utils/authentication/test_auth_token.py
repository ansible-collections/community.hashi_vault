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
    HashiVaultOptionAdapter,
    HashiVaultValueError,
)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    monkeypatch.delenv('VAULT_TOKEN', raising=False)
    monkeypatch.delenv('HOME', raising=False)


@pytest.fixture
def option_dict():
    return {
        'auth_method': 'fake',
        'token': None,
        'token_path': None,
        'token_file': '.vault-token',
        'token_validate': True,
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

    @staticmethod
    def _assert_token_option_not_set(set_opt):
        assert not any(
            (call.args and call.args[0] == 'token') or call.kwargs.get('key') == 'token'
            for call in set_opt.call_args_list
        )

    def test_auth_token_validate_by_path(self, auth_token, adapter, client, token_file_path, token_file_content):
        head, tail = os.path.split(token_file_path)
        adapter.set_option('token_path', head)
        adapter.set_option('token_file', tail)
        adapter.set_option('token_validate', False)

        with mock.patch.object(adapter, 'set_option', wraps=adapter.set_option) as set_opt:
            auth_token.validate()
            assert adapter.get_option('token') is None
            response = auth_token.authenticate(client, use_token=True, lookup_self=False)
            assert adapter.get_option('token') is None
            self._assert_token_option_not_set(set_opt)

        assert response['auth']['client_token'] == token_file_content
        assert client.token == token_file_content

    def test_auth_token_validate_by_home_env(self, auth_token, adapter, client, tmp_path):
        home_token = 'home-file-secret-token'
        (tmp_path / '.vault-token').write_text(home_token + '\n')
        adapter.set_option('token_validate', False)

        with mock.patch.dict(os.environ, {'HOME': str(tmp_path)}):
            with mock.patch.object(adapter, 'set_option', wraps=adapter.set_option) as set_opt:
                auth_token.validate()
                assert adapter.get_option('token') is None
                response = auth_token.authenticate(client, use_token=True, lookup_self=False)
                assert adapter.get_option('token') is None
                self._assert_token_option_not_set(set_opt)

        assert response['auth']['client_token'] == home_token
        assert client.token == home_token

    def test_auth_token_validate_by_env_var(self, auth_token, adapter, client):
        env_token = 'env-secret-token'
        adapter.set_option('token_validate', False)

        with mock.patch.dict(os.environ, {'VAULT_TOKEN': env_token}):
            with mock.patch.object(adapter, 'set_option', wraps=adapter.set_option) as set_opt:
                auth_token.validate()
                assert adapter.get_option('token') is None
                response = auth_token.authenticate(client, use_token=True, lookup_self=False)
                assert adapter.get_option('token') is None
                self._assert_token_option_not_set(set_opt)

        assert response['auth']['client_token'] == env_token
        assert client.token == env_token

    def test_auth_token_validate_ignores_env_when_option_missing(self, warner, deprecator, client, token_file_path, token_file_content):
        minimal_adapter = HashiVaultOptionAdapter.from_dict({'token_path': None, 'token_file': '.vault-token', 'token_validate': False})
        auth = HashiVaultAuthMethodToken(minimal_adapter, warner, deprecator)

        with mock.patch.dict(os.environ, {'VAULT_TOKEN': 'env-should-be-ignored'}):
            with pytest.raises(HashiVaultValueError, match=r'No Vault Token specified or discovered'):
                auth.validate()

        assert not minimal_adapter.has_option('token')

        head, tail = os.path.split(token_file_path)
        minimal_adapter.set_option('token_path', head)
        minimal_adapter.set_option('token_file', tail)
        with mock.patch.dict(os.environ, {'VAULT_TOKEN': 'env-should-be-ignored'}):
            auth.validate()
            response = auth.authenticate(client, use_token=True, lookup_self=False)

        assert not minimal_adapter.has_option('token')
        assert response['auth']['client_token'] == token_file_content
        assert client.token == token_file_content

    def test_auth_token_precedence_env_over_file(self, auth_token, adapter, client, token_file_path):
        env_token = 'env-priority-token'
        head, tail = os.path.split(token_file_path)
        adapter.set_option('token_path', head)
        adapter.set_option('token_file', tail)
        adapter.set_option('token_validate', False)

        with mock.patch.dict(os.environ, {'VAULT_TOKEN': env_token}):
            with mock.patch.object(adapter, 'set_option', wraps=adapter.set_option) as set_opt:
                auth_token.validate()
                assert adapter.get_option('token') is None
                response = auth_token.authenticate(client, use_token=True, lookup_self=False)
                assert adapter.get_option('token') is None
                self._assert_token_option_not_set(set_opt)

        assert response['auth']['client_token'] == env_token
        assert client.token == env_token

    def test_auth_token_precedence_direct_over_env_and_file(self, auth_token, adapter, client, token, token_file_path):
        head, tail = os.path.split(token_file_path)
        adapter.set_option('token', token)
        adapter.set_option('token_path', head)
        adapter.set_option('token_file', tail)
        adapter.set_option('token_validate', False)

        with mock.patch.dict(os.environ, {'VAULT_TOKEN': 'env-lower-priority'}):
            auth_token.validate()

        assert adapter.get_option('token') == token
        response = auth_token.authenticate(client, use_token=True, lookup_self=False)
        assert adapter.get_option('token') == token
        assert response['auth']['client_token'] == token
        assert client.token == token

    def test_auth_token_validate_resets_cached_token(self, auth_token, adapter, client, token_file_path, token_file_content):
        head, tail = os.path.split(token_file_path)
        adapter.set_option('token_path', head)
        adapter.set_option('token_file', tail)
        adapter.set_option('token_validate', False)

        auth_token.validate()
        first_response = auth_token.authenticate(client, use_token=True, lookup_self=False)
        assert first_response['auth']['client_token'] == token_file_content
        assert client.token == token_file_content

        # Overwrite cached token on a subsequent valid validate()
        second_token = 'second-env-token'
        with mock.patch.dict(os.environ, {'VAULT_TOKEN': second_token}):
            auth_token.validate()
        second_response = auth_token.authenticate(client, use_token=True, lookup_self=False)
        assert second_response['auth']['client_token'] == second_token
        assert client.token == second_token

        # Clear cached token when a subsequent validate() fails
        adapter.set_option('token_path', None)
        with pytest.raises(HashiVaultValueError, match=r'No Vault Token specified or discovered'):
            auth_token.validate()

        stale_response = auth_token.authenticate(client, use_token=True, lookup_self=False)
        assert stale_response['auth']['client_token'] is None
        assert client.token is None

    def test_auth_token_authenticate_without_validate_and_no_token(self, auth_token, adapter, client):
        adapter.set_option('token_validate', False)

        with mock.patch.dict(os.environ, {'VAULT_TOKEN': 'should-not-be-read'}):
            response = auth_token.authenticate(client, use_token=True, lookup_self=False)

        assert response['auth']['client_token'] is None
        assert client.token is None
        assert adapter.get_option('token') is None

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
