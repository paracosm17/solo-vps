"""Select the proxy lifecycle from the checked-in native adapter qualification."""

from pathlib import Path
import re

from ansible.errors import AnsibleFilterError


def proxy_source_qualified(_):
    source = Path(__file__).resolve().parents[1] / 'module_utils/solo_vps_proxy_completion.py'
    try:
        flags = re.findall(r'(?m)^SUPPORTED = (False|True)$', source.read_text())
    except OSError:
        flags = []
    if flags not in (['False'], ['True']):
        raise AnsibleFilterError('The native proxy qualification flag could not be verified.')
    return flags == ['True']


class FilterModule:
    def filters(self):
        return {'solo_vps_proxy_source_qualified': proxy_source_qualified}
