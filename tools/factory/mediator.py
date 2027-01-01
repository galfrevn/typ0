"""Trusted single-call inference mediator with durable reservation accounting."""

from dataclasses import dataclass
from hashlib import sha256
from typing import Callable
from urllib.parse import urlsplit

from .policy import _identifier
from .resources import Account, Budget, Resources

_MAX = (1 << 63) - 1


def _token(value):
    return (type(value) is str and 0 < len(value) <= 512
            and all(33 <= ord(ch) <= 126 for ch in value))


def _money(value):
    if type(value) is not int or value < 0 or value > _MAX:
        raise ValueError("invalid_money")
    return value


def _bound(value):
    _money(value)
    if value == 0:
        raise ValueError("missing_bound")
    return value


def _resources(money):
    return Resources(_money(money), 0, 0, 0, 0, 0, 0)


@dataclass(frozen=True)
class Tariff:
    identifier: str
    input_microusd_per_byte: int
    output_microusd_per_token: int
    fixed_microusd: int
    verified: bool
    free: bool = False
    proof: str = ""

    def __post_init__(self):
        if not _token(self.identifier) or self.verified is not True:
            raise ValueError("unverified_tariff")
        rates = (self.input_microusd_per_byte,
                 self.output_microusd_per_token, self.fixed_microusd)
        for rate in rates:
            _money(rate)
        free = not any(rates)
        if free:
            if self.free is not True or type(self.proof) is not str or not self.proof.strip():
                raise ValueError("free_requires_proof")
        elif self.free is not False:
            raise ValueError("inconsistent_free")

    def worst_case(self, input_bytes, max_output_tokens):
        _money(input_bytes)
        _bound(max_output_tokens)
        total = (self.fixed_microusd
                 + input_bytes * self.input_microusd_per_byte
                 + max_output_tokens * self.output_microusd_per_token)
        return _money(total)


@dataclass(frozen=True)
class TrustedProvider:
    name: str
    destination: str
    model: str
    tariff: Tariff
    max_input_bytes: int
    max_output_tokens: int
    max_output_bytes: int

    def __post_init__(self):
        if not _token(self.name) or not _token(self.model):
            raise ValueError("invalid_provider_identifier")
        if type(self.tariff) is not Tariff:
            raise ValueError("invalid_tariff")
        if not _token(self.destination):
            raise ValueError("invalid_destination")
        try:
            parsed = urlsplit(self.destination)
            parsed.port
        except ValueError:
            raise ValueError("invalid_destination")
        if (parsed.scheme != "https" or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or parsed.query or parsed.fragment):
            raise ValueError("invalid_destination")
        for bound in (self.max_input_bytes, self.max_output_tokens, self.max_output_bytes):
            _bound(bound)


class TrustedInferenceMediator:
    def __init__(self, budget, authority, receipt_verifier, providers):
        if (type(budget) is not Budget or not callable(authority)
                or not callable(receipt_verifier)):
            raise ValueError("invalid_mediator_trust")
        table = {}
        try:
            items = list(providers)
        except TypeError:
            raise ValueError("invalid_providers")
        if not items:
            raise ValueError("missing_providers")
        for item in items:
            if type(item) is not tuple or len(item) != 2:
                raise ValueError("invalid_provider_binding")
            spec, call = item
            if type(spec) is not TrustedProvider or not callable(call):
                raise ValueError("invalid_provider_binding")
            if spec.name in table:
                raise ValueError("duplicate_provider")
            table[spec.name] = (spec, call)
        self._budget = budget
        self._authority = authority
        self._receipt_verifier = receipt_verifier
        self._providers = table

    def invoke(self, request_id, account, generation, prompt,
               data_permission, max_output_tokens):
        if not _token(request_id):
            raise ValueError("invalid_request_id")
        if type(account) is not Account or not _token(account.provider):
            raise ValueError("invalid_account")
        account.keys()
        if type(generation) is not int or generation < 0:
            raise ValueError("invalid_generation")
        if type(prompt) is not bytes:
            raise ValueError("invalid_prompt")
        if not _token(data_permission):
            raise ValueError("invalid_data_permission")
        _bound(max_output_tokens)
        binding = self._providers.get(account.provider)
        if binding is None:
            raise PermissionError("unknown_provider")
        spec, call = binding
        if (len(prompt) > spec.max_input_bytes
                or max_output_tokens > spec.max_output_tokens):
            raise PermissionError("bound_exceeded")
        spend = spec.tariff.worst_case(len(prompt), max_output_tokens)
        maximum = _resources(spend)
        scope = dict(account=account, generation=generation, model=spec.model,
                     endpoint=spec.destination, prompt_hash=sha256(prompt).hexdigest(),
                     data_permission=data_permission, request_id=request_id,
                     max_spend=maximum, provider=spec.name)
        if self._authority(**scope) is not True:
            raise PermissionError("authority_denied")
        self._budget.reserve(request_id, account, maximum)
        if self._authority(**scope) is not True:
            raise PermissionError("authority_revoked")
        result = call(request_id, spec.destination, spec.model,
                      prompt, max_output_tokens)
        if type(result) is not tuple or len(result) != 3:
            raise PermissionError("invalid_provider_result")
        text, actual, receipt = result
        actual = _money(actual)
        # Suspend overrun before parsing output.
        if actual > spend:
            self._budget._suspend_overrun(request_id, receipt, actual)
        if type(text) is not bytes or len(text) > spec.max_output_bytes:
            raise PermissionError("oversized_or_invalid_result")
        if not _token(receipt):
            raise PermissionError("missing_receipt")
        self._budget.settle(request_id, receipt, _resources(actual), retired=True)
        if self._authority(**scope) is not True:
            raise PermissionError("authorization_revoked")
        return result

    def reconcile(self, request_id, receipt, actual_microusd, evidence):
        if not _token(request_id) or not _token(receipt):
            raise ValueError("invalid_receipt_identity")
        actual = _money(actual_microusd)
        if self._receipt_verifier(request_id, receipt, actual, evidence) is not True:
            raise PermissionError("unverified_receipt")
        # Overrun takes precedence over receipt mismatch.
        if actual >= 1 << 53 or not _identifier(receipt):
            self._budget._suspend_overrun(request_id, receipt, actual)
        return self._budget.settle(
            request_id, receipt, _resources(actual), retired=True)
