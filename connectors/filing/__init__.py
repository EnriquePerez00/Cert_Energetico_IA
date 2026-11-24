from connectors.filing.base import FilingConnector, FilingValidationResult, SubmissionReceipt
from connectors.filing.es_ct_icaen import IcaenFilingConnector
from connectors.filing.stub_generic import GenericStubFilingConnector


def get_filing_connector(connector_id: str) -> FilingConnector:
    registry: dict[str, FilingConnector] = {
        "es-ct-icaen": IcaenFilingConnector(),
        "stub-generic": GenericStubFilingConnector(),
    }
    return registry.get(connector_id, GenericStubFilingConnector())


__all__ = [
    "FilingConnector",
    "FilingValidationResult",
    "GenericStubFilingConnector",
    "IcaenFilingConnector",
    "SubmissionReceipt",
    "get_filing_connector",
]
