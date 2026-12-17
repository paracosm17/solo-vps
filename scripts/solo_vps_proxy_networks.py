"""Private, bounded network evidence for the reviewed standalone Coolify path.

Pure classification plus private checkpoint-member storage; no Docker commands
or public result fields. The caller supplies a nonce-bound native model and a verified local inventory.
"""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import stat


class NetworkError(ValueError):
    pass


MAX_NETWORKS = 256
MAX_PEERS = 256
MAX_MEMBERS = 512
ID = re.compile(r'[0-9a-f]{64}')
NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}')
UUID = re.compile(r'[A-Za-z0-9-]{1,64}')
SYSTEM = frozenset({'bridge', 'host', 'none', 'default'})
OWNER_LABELS = frozenset({
    'coolify.type', 'coolify.serviceUuid', 'coolify.service.subUuid',
    'com.docker.compose.project', 'com.docker.compose.service',
})


def require(condition):
    if not condition:
        raise NetworkError('Network provenance or identity could not be verified')


def matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def fields(value, keys):
    require(isinstance(value, dict) and value.keys() == keys)


def bounded_list(value, limit):
    require(isinstance(value, list) and len(value) <= limit)
    return value


def name_set(value):
    require(isinstance(value, (list, tuple, set, frozenset)) and len(value) <= MAX_NETWORKS)
    require(all(matches(NAME, n) and n not in SYSTEM for n in value))
    require(len(set(value)) == len(value))
    return set(value)


def validate_model(value):
    """Validate the minimal native projection before using any of its fields."""
    fields(value, {'ensure', 'running', 'services'})
    ensure = name_set(bounded_list(value['ensure'], MAX_NETWORKS))
    running = name_set(bounded_list(value['running'], MAX_NETWORKS))
    require(running <= ensure)
    owners = {}
    total_members = 0
    for service in bounded_list(value['services'], MAX_PEERS):
        fields(service, {'uuid', 'destination', 'networks', 'members'})
        uuid = service['uuid']
        require(matches(UUID, uuid) and uuid not in owners)
        require(matches(NAME, service['destination']) and service['destination'] in running)
        networks = name_set(bounded_list(service['networks'], MAX_NETWORKS))
        require(networks <= running)
        members = {}
        names = set()
        for member in bounded_list(service['members'], MAX_MEMBERS):
            fields(member, {'uuid', 'name'})
            key, name = member['uuid'], member['name']
            require(matches(UUID, key) and key not in members and matches(NAME, name) and name not in names)
            members[key] = name
            names.add(name)
            total_members += 1
        require(total_members <= MAX_MEMBERS)
        owners[uuid] = (networks, members)
    return ensure, running, owners


def validate_evidence(value):
    """Return canonical, limited network proof; never accept arbitrary metadata."""
    require(isinstance(value, dict) and 0 < len(value) <= MAX_NETWORKS)
    names = name_set(list(value))
    ids, endpoint_ids, owners = set(), set(), {}
    peer_count = 0
    result = {}
    for name in sorted(names):
        row = value[name]
        fields(row, {'id', 'kind', 'peers'})
        identity = row['id']
        require(matches(ID, identity) and identity not in ids)
        ids.add(identity)
        require(row['kind'] in ('declared', 'service'))
        peers = bounded_list(row['peers'], MAX_PEERS)
        require(bool(peers) == (row['kind'] == 'service'))
        containers, endpoints = set(), set()
        for peer in peers:
            fields(peer, {'container_id', 'endpoint_id', 'service_uuid', 'member_uuid'})
            container, endpoint = peer['container_id'], peer['endpoint_id']
            require(matches(ID, container) and container not in containers)
            require(matches(ID, endpoint) and endpoint not in endpoints)
            require(matches(UUID, peer['service_uuid']) and matches(UUID, peer['member_uuid']))
            owner = (peer['service_uuid'], peer['member_uuid'])
            require(endpoint not in endpoint_ids and owners.get(container, owner) == owner)
            endpoint_ids.add(endpoint)
            owners[container] = owner
            containers.add(container)
            endpoints.add(endpoint)
            peer_count += 1
        require(peer_count <= MAX_MEMBERS)
        result[name] = {'id': identity, 'kind': row['kind'],
                        'peers': sorted((dict(peer) for peer in peers), key=lambda peer: peer['container_id'])}
    return result


def _network_rows(rows):
    by_name, identities, endpoint_ids = {}, set(), set()
    for row in bounded_list(rows, MAX_NETWORKS):
        fields(row, {'name', 'id', 'driver', 'scope', 'internal', 'endpoints'})
        name, identity = row['name'], row['id']
        require(matches(NAME, name) and name not in by_name and matches(ID, identity) and identity not in identities)
        require(isinstance(row['driver'], str) and isinstance(row['scope'], str) and type(row['internal']) is bool)
        endpoints = row['endpoints']
        require(isinstance(endpoints, dict) and len(endpoints) <= MAX_PEERS)
        require(all(matches(ID, k) and matches(ID, v) for k, v in endpoints.items()))
        values = set(endpoints.values())
        require(len(values) == len(endpoints) and not values & endpoint_ids)
        endpoint_ids.update(values)
        by_name[name] = row
        identities.add(identity)
    return by_name


def _attachment_rows(attachments, container_id, running, networks):
    require(isinstance(attachments, dict) and len(attachments) <= MAX_NETWORKS)
    output = {}
    for name, attachment in attachments.items():
        require(matches(NAME, name))
        fields(attachment, {'id', 'endpoint'})
        if name in SYSTEM:
            continue
        require(name in networks)
        row = networks[name]
        endpoint = attachment['endpoint']
        require(attachment['id'] == row['id'])
        if running:
            require(matches(ID, endpoint) and row['endpoints'].get(container_id) == endpoint)
        else:
            require(endpoint == '' and container_id not in row['endpoints'])
        output[name] = endpoint
    return output


def classify(declared, model, inventory, *, expected=None, partial=False):
    """Prove planned == attached; for recovery compare the exact saved proof.

    A missing/partially attached proxy is accepted only against an existing
    proof and never for a new checkpoint. Dynamic proof is deliberately
    limited to modern running service members on this server.
    """
    require(type(partial) is bool and (not partial or expected is not None))
    saved = validate_evidence(expected) if expected is not None else None
    declared = name_set(declared)
    require(bool(declared))
    ensure, running, owners = validate_model(model)
    fields(inventory, {'proxy', 'networks', 'peers'})
    networks = _network_rows(inventory['networks'])
    proxy = inventory['proxy']
    proxy_id = None
    attached = set()
    observed = {}
    if proxy is not None:
        fields(proxy, {'id', 'attachments'})
        proxy_id = proxy['id']
        require(matches(ID, proxy_id))
        # The supplied proxy endpoints must be real; system attachments are
        # never part of the supported proxy network profile.
        observed[proxy_id] = _attachment_rows(proxy['attachments'], proxy_id, True, networks)
        attached = set(observed[proxy_id])
        require(set(proxy['attachments']) == attached)
    elif not partial:
        raise NetworkError('A current proxy is required for new network evidence')

    discovered, peers, witnesses = set(), set(), {}
    for peer in bounded_list(inventory['peers'], MAX_PEERS):
        fields(peer, {'id', 'running', 'labels', 'attachments'})
        identity = peer['id']
        require(matches(ID, identity) and identity != proxy_id and identity not in peers)
        peers.add(identity)
        require(type(peer['running']) is bool and isinstance(peer['labels'], dict)
                and peer['labels'].keys() <= OWNER_LABELS)
        labels = peer['labels']
        require(all(isinstance(v, str) and len(v) <= 128 for v in labels.values()))
        endpoints = _attachment_rows(peer['attachments'], identity, peer['running'], networks)
        observed[identity] = endpoints
        discovered.update(endpoints)
        for name, endpoint in endpoints.items():
            if name in declared:
                continue
            service, member = labels.get('coolify.serviceUuid'), labels.get('coolify.service.subUuid')
            require(peer['running'] and labels.get('coolify.type') == 'service'
                    and matches(UUID, service) and service in owners and matches(UUID, member)
                    and labels.get('com.docker.compose.project') == service)
            allowed, members = owners[service]
            require(name in allowed and member in members
                    and labels.get('com.docker.compose.service') == members[member])
            witnesses.setdefault(name, []).append({'container_id': identity, 'endpoint_id': endpoint,
                                                    'service_uuid': service, 'member_uuid': member})

    # The two directions of Docker inspection must agree for every observed
    # container. Unmanaged endpoints on a legitimate shared network are not
    # ownership evidence and do not grant additional network admission.
    for name, row in networks.items():
        if name in SYSTEM:
            continue
        for identity, endpoint in row['endpoints'].items():
            if identity in observed:
                require(observed[identity].get(name) == endpoint)

    planned = declared | discovered
    require(ensure <= planned and planned <= networks.keys())
    for name in planned | ensure:
        row = networks[name]
        require(row['driver'] == 'bridge' and row['scope'] == 'local' and not row['internal'])
    require(planned - declared <= running and planned - declared == witnesses.keys())
    require(attached <= planned if partial else attached == planned)
    result = validate_evidence({
        name: {'id': networks[name]['id'], 'kind': 'declared' if name in declared else 'service',
               'peers': witnesses.get(name, [])}
        for name in planned
    })
    require(saved is None or result == saved)
    return result


CHECKPOINT_MEMBER = 'network-evidence.json'
MAX_MEMBER_BYTES = 256 * 1024
FINGERPRINT = re.compile(r'sha256:[0-9a-f]{64}')
INSTALLATION = re.compile(r'[0-9a-f]{32}')


def validate_binding(value):
    fields(value, {'installation_id', 'host_keys_sha256'})
    require(matches(INSTALLATION, value['installation_id'])
            and matches(ID, value['host_keys_sha256']))
    return dict(value)


def unique_fields(pairs):
    value = {}
    for key, item in pairs:
        require(key not in value)
        value[key] = item
    return value


@contextmanager
def _checkpoint_directory(path, owner_uid):
    require(isinstance(path, Path) and path.is_absolute()
            and path.name.startswith('proxy-') and '..' not in path.parts)
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        info = os.fstat(fd)
        require(info.st_uid == owner_uid and stat.S_IMODE(info.st_mode) == 0o700)
        yield fd
    finally:
        os.close(fd)


def _member_document(path, fingerprint, binding, evidence):
    require(matches(FINGERPRINT, fingerprint))
    return {'schema': 2, 'checkpoint': str(path), 'fingerprint': fingerprint,
            'binding': validate_binding(binding), 'networks': validate_evidence(evidence)}


def write_checkpoint_member(path, fingerprint, binding, evidence, *, owner_uid=0):
    # Only create in a newly prepared checkpoint. Never replace an old proof.
    document = _member_document(path, fingerprint, binding, evidence)
    raw = (json.dumps(document, sort_keys=True, separators=(',', ':')) + '\n').encode('ascii')
    require(len(raw) <= MAX_MEMBER_BYTES)
    with _checkpoint_directory(path, owner_uid) as directory:
        fd = os.open(CHECKPOINT_MEMBER, os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                     os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=directory)
        with os.fdopen(fd, 'wb') as stream:
            info = os.fstat(stream.fileno())
            require(info.st_uid == owner_uid and stat.S_ISREG(info.st_mode)
                    and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.fsync(directory)
    return hashlib.sha256(raw).hexdigest()


def read_checkpoint_member(path, checksum, fingerprint, binding, networks, *, owner_uid=0):
    require(matches(ID, checksum) and matches(FINGERPRINT, fingerprint))
    validate_binding(binding)
    expected = name_set(networks)
    with _checkpoint_directory(path, owner_uid) as directory:
        fd = os.open(CHECKPOINT_MEMBER, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK |
                     os.O_CLOEXEC, dir_fd=directory)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            require(info.st_uid == owner_uid and stat.S_ISREG(info.st_mode)
                    and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1
                    and 0 < info.st_size <= MAX_MEMBER_BYTES)
            raw = stream.read(MAX_MEMBER_BYTES + 1)
    require(0 < len(raw) <= MAX_MEMBER_BYTES and hashlib.sha256(raw).hexdigest() == checksum)
    document = json.loads(raw, object_pairs_hook=unique_fields)
    fields(document, {'schema', 'checkpoint', 'fingerprint', 'binding', 'networks'})
    require(type(document['schema']) is int and document['schema'] == 2
            and document['checkpoint'] == str(path) and document['fingerprint'] == fingerprint
            and document['binding'] == binding)
    result = validate_evidence(document['networks'])
    require(set(result) == expected)
    return result
