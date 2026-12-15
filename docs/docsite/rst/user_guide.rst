.. _ansible_collections.community.hashi_vault.docsite.user_guide:

**********
User guide
**********

The `community.hashi_vault collection <https://galaxy.ansible.com/community/hashi_vault>`_ offers Ansible content for working with `HashiCorp Vault <https://www.vaultproject.io/>`_.

.. note::

  This guide is a work-in-progress and should not be considered complete. Use it in conjunction with plugin documentation.

.. contents::
  :local:
  :depth: 1


.. _ansible_collections.community.hashi_vault.docsite.user_guide.requirements:

Requirements
============

The content in ``community.hashi_vault`` requires the `hvac <https://hvac.readthedocs.io/en/stable/>`_ library.

.. code-block:: shell-session

    $ pip install hvac

``hvac`` version specifics
--------------------------

In general, we recommend using the latest version of ``hvac`` that is supported for your given Python version because that is what we test against.

As of ``community.hashi_vault`` version ``5.0.0`` we are setting a minimum supported version of ``hvac``.

**The current required minimum** ``hvac`` **version is** ``1.2.1``.

Other requirements
------------------

* ``boto3`` (only if loading credentials from a boto session, for example using an AWS profile or IAM role credentials)
* ``azure-identity`` (only if using a service principal or managed identity)
* ``requests`` — with ``requests>=2.28,<2.29``, setting certain options (``token``, ``namespace``) to values that come from lookups will raise an exception, do to Ansible's marking of the values as "unsafe" for templating. We recommend using ``requests>=2.29``, which won't work with Python 3.6.

Retrying failed requests
========================

Via the ``retries`` parameter, you can control what happens when a request to Vault fails, and automatically retry certain requests. Retries are based on the `urllib3 Retry class <https://urllib3.readthedocs.io/en/latest/reference/urllib3.util.html#urllib3.util.Retry>`_ and so all of its options are supported.

Retries are disabled by default.

In ``community.hashi_vault`` you can specify the ``retries`` parameter in two ways:

* Set a positive number (integer), where ``0`` disables retries and any positive number sets the number of tries, with the rest of the retry parameters using the collection defaults.
* Set a dictionary, where you can set any field that the ``Retry`` class can be initialized with, in order to fully customize your retry experience.


About the collection defaults
-----------------------------

The collection uses its own set of recommended defaults for retries, including which HTTP status codes to retry, which HTTP methods are subject to retries, and the backoff factor used. **These defaults are subject to change at any time (in any release) and won't be considered breaking changes.** By setting ``retries`` to a number you are opting in to trust the defaults in the collection. To enable retries with full control over its behavior, be sure to specify a dictionary.

Current Defaults (always check the source code to confirm the defaults in your specific collection version):

.. code-block:: yaml

    status_forcelist:
      # https://www.vaultproject.io/api#http-status-codes
      # 429 is usually a "too many requests" status, but in Vault it's the default health status response for standby nodes.
      - 412 # Precondition failed. Returned on Enterprise when a request can't be processed yet due to some missing eventually consistent data. Should be retried, perhaps with a little backoff.
      - 500 # Internal server error. An internal error has occurred, try again later. If the error persists, report a bug.
      - 502 # A request to Vault required Vault making a request to a third party; the third party responded with an error of some kind.
      - 503 # Vault is down for maintenance or is currently sealed. Try again later.
    allowed_methods: null # None allows retries on all methods, including those which may not be considered idempotent, like POST
    backoff_factor: 0.3

Any of the ``Retry`` class's parameters that are not specified in the collection defaults or in your custom dictionary, are initialized using the class's defaults, with one exception: the ``raise_on_status`` parameter is always set to ``false`` unless you explicitly added it your custom dictionary. The reason is that this lets our error handling look for the expected ``hvac`` exceptions, instead of the ``Retry``-specfic exceptions. It is recommended that you don't override this as it may cause unexpected error messages on common failures if they are retried.

Controlling retry warnings
--------------------------

By default, if a retry is performed, a warning will be emitted that shows how many retries are remaining. This can be controlled with the ``retry_action`` option which defaults to ``warn``. It is recommended to keep this enabled unless you have other processes that will be thrown off by the warning output.

A note about timeouts
---------------------

Consider setting the ``timeout`` option appropriately when using retries, as a connection timeout doesn't count toward time between retries (backoff). A long timeout can cause very long delays for a connection that isn't going to recover, multiplied by number of retries.

However, also consider the type of request being made, and the auth method in use. Because Vault auth methods may have their own dependencies on other systems (an LDAP server, a cloud provider like AWS, a required MFA prompt that depends on a human to respond), the time to complete a request could be quite long, and setting a timeout too short will prevent an otherwise successful request from completing.

Using a Vault token helper
==========================

The Vault CLI can delegate the storage of its token to an external program called a `token helper <https://developer.hashicorp.com/vault/docs/commands/token-helper>`_. If you log in with the Vault CLI outside of Ansible and your token is kept by such a helper, the ``token`` auth method can retrieve it by setting the ``token_helper`` option to the path of the helper executable.

.. code-block:: yaml+jinja

    - name: Read a secret with the token returned by a token helper
      ansible.builtin.debug:
        msg: "{{ lookup('community.hashi_vault.vault_read', 'secret/data/hello', token_helper='/usr/local/bin/my-token-helper') }}"

Like other options, it can also be set for all plugins through the ``ansible_hashi_vault_token_helper`` variable, the ``ANSIBLE_HASHI_VAULT_TOKEN_HELPER`` environment variable, or the ``token_helper`` key in the ``[hashi_vault_collection]`` section of ``ansible.cfg``.

A few things to be aware of:

* The helper is only used when no token was supplied (through the ``token`` option or the environment), and it takes precedence over the token file.
* The helper is run with the single argument ``get``. The collection never stores or erases tokens through the helper, and other auth methods do not use it.
* Token helpers usually rely on the ``VAULT_ADDR`` environment variable to tell Vault servers apart, so the helper is run with ``VAULT_ADDR`` set to the value of the ``url`` option, however that option was supplied.
* The Vault CLI configuration file is not read; the helper configured there is not discovered automatically.
* In modules, the helper is run on the target host.
