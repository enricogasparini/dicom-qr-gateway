"""End-to-end tests against real pynetdicom servers on localhost.

They read the bytes that a PACS receives, so a value that changes on its way to the
network cannot pass unseen. All patients and studies here are synthetic.
"""

from __future__ import annotations

import contextlib
import logging
import socket
import threading
import time
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pydicom.dataset import Dataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, generate_uid
from pynetdicom import AE, evt
from pynetdicom.dimse_primitives import C_ECHO
from pynetdicom.pdu import A_ABORT_RQ
from pynetdicom.sop_class import (  # type: ignore[attr-defined]
    SecondaryCaptureImageStorage,
    StudyRootQueryRetrieveInformationModelFind,
    StudyRootQueryRetrieveInformationModelMove,
)

from services import dicom_client
from services.dicom_client import DicomOperationError
from services.limited_socket import LimitedSocket, limit_transfers

PATIENT = "AB-123"
OTHER_PATIENT = "ABX123"


def _study(patient_id: str | None, uid: str | None, **values: object) -> Dataset:
    ds = Dataset()
    ds.QueryRetrieveLevel = "STUDY"
    if patient_id is not None:
        ds.PatientID = patient_id
    if uid is not None:
        ds.StudyInstanceUID = uid
    ds.StudyDate = "20240101"
    ds.ModalitiesInStudy = "CT"
    for name, value in values.items():
        setattr(ds, name, value)
    return ds


def _image() -> Dataset:
    ds = Dataset()
    ds.SOPClassUID = SecondaryCaptureImageStorage
    ds.SOPInstanceUID = generate_uid()
    ds.PatientID = PATIENT
    ds.file_meta = FileMetaDataset()
    ds.file_meta.TransferSyntaxUID = ExplicitVRLittleEndian
    ds.is_little_endian = True
    ds.is_implicit_VR = False
    return ds


def _element(raw: bytes, group: int, element: int) -> bytes | None:
    """Return the value of one element from an Implicit VR Little Endian identifier."""
    position = 0
    while position < len(raw):
        tag = (
            int.from_bytes(raw[position : position + 2], "little"),
            int.from_bytes(raw[position + 2 : position + 4], "little"),
        )
        length = int.from_bytes(raw[position + 4 : position + 8], "little")
        if tag == (group, element):
            return raw[position + 8 : position + 8 + length]
        position += 8 + length
    return None


@pytest.fixture
def pacs():
    """A PACS that answers with ``matches`` and sends ``images`` for each C-MOVE."""
    state = SimpleNamespace(
        matches=[],
        find_status=0xFF00,
        images=1,
        finds=[],
        moves=[],
        stored=[],
        associations=0,
        on_request=lambda event: None,
    )

    def on_find(event):
        state.finds.append(event.request.Identifier.getvalue())
        state.on_request(event)
        for match in state.matches:
            yield state.find_status, match

    def on_move(event):
        state.moves.append(event.request.Identifier.getvalue())
        state.on_request(event)
        yield "127.0.0.1", state.destination_port
        yield state.images
        for _ in range(state.images):
            yield 0xFF00, _image()

    def on_store(event):
        state.stored.append(event.request.AffectedSOPInstanceUID)
        return 0x0000

    def on_accepted(event):
        state.associations += 1

    destination_ae = AE(ae_title="DEST")
    destination_ae.add_supported_context(SecondaryCaptureImageStorage, ExplicitVRLittleEndian)
    destination = destination_ae.start_server(
        ("127.0.0.1", 0), block=False, evt_handlers=[(evt.EVT_C_STORE, on_store)]
    )
    ae = AE(ae_title="PACS")
    ae.add_supported_context(StudyRootQueryRetrieveInformationModelFind)
    ae.add_supported_context(StudyRootQueryRetrieveInformationModelMove)
    ae.add_requested_context(SecondaryCaptureImageStorage, ExplicitVRLittleEndian)
    server = ae.start_server(
        ("127.0.0.1", 0),
        block=False,
        evt_handlers=[
            (evt.EVT_C_FIND, on_find),
            (evt.EVT_C_MOVE, on_move),
            (evt.EVT_ACCEPTED, on_accepted),
        ],
    )
    state.destination_port = destination.server_address[1]
    state.port = server.server_address[1]
    state.server = server
    yield state
    server.shutdown()
    destination.shutdown()


def _body(pacs, **overrides: object) -> dict[str, object]:
    return {
        "pacs_ip": "127.0.0.1",
        "pacs_port": pacs.port,
        "pacs_ae_title": "PACS",
        "c_find_ae_title": "GATEWAY",
        "c_move_ae_title": "DEST",
        "patient_id": PATIENT,
        **overrides,
    }


def _find(pacs, patient_id: str, modalities: list[str] | None = None) -> list[Dataset]:
    return dicom_client.c_find_studies(
        pacs_ip="127.0.0.1",
        pacs_port=pacs.port,
        pacs_ae_title="PACS",
        scu_ae_title="GATEWAY",
        patient_id=patient_id,
        modalities=modalities,
    )


def test_the_patient_id_reaches_the_pacs_unchanged_and_the_images_arrive(client, pacs):
    pacs.matches = [_study(PATIENT, "1.2.1")]
    pacs.images = 2
    r = client.post("/qr", json=_body(pacs))
    assert r.status_code == 200
    assert r.json()["success_count"] == 1
    assert [_element(raw, 0x0010, 0x0020) for raw in pacs.finds] == [b"AB-123"]
    assert [_element(raw, 0x0010, 0x0020) for raw in pacs.moves] == [b"AB-123"]
    assert [_element(raw, 0x0020, 0x000D) for raw in pacs.moves] == [b"1.2.1\x00"]
    assert len(pacs.stored) == 2


@pytest.mark.parametrize(
    "patient_id", ["AB\u2013123", "AB\uff0d123", "\uff11\uff12\uff13", "M\u00dc1"]
)
def test_an_id_outside_ascii_never_reaches_the_pacs(client, pacs, patient_id):
    pacs.matches = [_study(PATIENT, "1.2.1"), _study(OTHER_PATIENT, "1.2.2")]
    r = client.post("/qr", json=_body(pacs, patient_id=patient_id))
    assert r.status_code == 400
    assert pacs.finds == []
    assert pacs.moves == []


@pytest.mark.parametrize(
    ("patient_id", "modalities"), [("AB\u2013123", None), (PATIENT, ["C\u2013"])]
)
def test_the_client_refuses_to_send_text_that_dicom_would_change(pacs, patient_id, modalities):
    # The HTTP layer rejects these first. This guard is for any other caller.
    with pytest.raises(DicomOperationError, match="cannot be sent"):
        _find(pacs, patient_id, modalities)
    assert pacs.finds == []


def test_the_client_never_moves_with_text_that_dicom_would_change(pacs):
    result = dicom_client.c_move_studies(
        pacs_ip="127.0.0.1",
        pacs_port=pacs.port,
        pacs_ae_title="PACS",
        scu_ae_title="GATEWAY",
        move_destination_ae="DEST",
        patient_id="AB\u2013123",
        study_instance_uids=["1.2.1"],
    )
    assert (result.success_count, result.total_count) == (0, 1)
    assert pacs.moves == []


@pytest.mark.parametrize("position", [0, 1, 2])
@pytest.mark.parametrize(
    ("requested", "returned"),
    [
        (PATIENT, OTHER_PATIENT),
        (PATIENT, PATIENT.lower()),
        ("00123", "123"),
        ("123", "00123"),
        (PATIENT, None),
        (PATIENT, ""),
        (PATIENT, [PATIENT, OTHER_PATIENT]),
    ],
)
def test_a_match_for_another_patient_stops_the_request(
    client, pacs, caplog, requested, returned, position
):
    pacs.matches = [_study(requested, f"1.2.{n}") for n in range(2)]
    wrong = _study(None, "1.2.9", PatientName="OTHER^PATIENT")
    if returned is not None:
        wrong.PatientID = returned
    pacs.matches.insert(position, wrong)
    with caplog.at_level(logging.INFO):
        r = client.post("/qr", json=_body(pacs, patient_id=requested))
    assert r.status_code == 502
    assert r.json()["operation"] == "C-FIND"
    if returned and isinstance(returned, str):
        assert r.json()["message"].endswith("or the same ID written another way")
    assert pacs.moves == []
    assert pacs.stored == []
    if isinstance(returned, str) and returned not in ("", "123"):
        assert returned not in r.text
        assert returned not in caplog.text
    assert "OTHER^PATIENT" not in r.text + caplog.text


def test_a_filter_does_not_hide_a_match_for_another_patient(client, pacs):
    wrong = _study(OTHER_PATIENT, "1.2.9", ModalitiesInStudy="US", StudyDate="19900101")
    pacs.matches = [_study(PATIENT, "1.2.1"), wrong]
    r = client.post("/qr", json=_body(pacs, modalities=["CT"], max_years_old=200, max_results=1))
    assert r.status_code == 502
    assert pacs.moves == []


def test_padding_around_the_returned_patient_id_does_not_matter(client, pacs):
    pacs.matches = [_study(f"  {PATIENT}   ", "1.2.1")]
    assert client.post("/qr", json=_body(pacs)).status_code == 200


@pytest.mark.parametrize("uid", [None, "", " "])
def test_a_match_without_a_study_uid_is_a_pacs_error(client, pacs, uid):
    pacs.matches = [_study(PATIENT, "1.2.1"), _study(PATIENT, uid)]
    body = _body(pacs)
    del body["c_move_ae_title"]
    r = client.post("/q", json=body)
    assert r.status_code == 502
    assert r.json()["message"] == "PACS returned a study without a Study Instance UID"


def test_the_modality_filter_applies_to_a_plain_pending_match(client, pacs):
    pacs.matches = [
        _study(PATIENT, "1.2.1", ModalitiesInStudy=["SR", "CT"]),
        _study(PATIENT, "1.2.2", ModalitiesInStudy="US"),
    ]
    r = client.post("/qr", json=_body(pacs, modalities=["CT"]))
    assert r.status_code == 200
    assert [_element(raw, 0x0020, 0x000D) for raw in pacs.moves] == [b"1.2.1\x00"]


def test_a_success_that_sent_no_image_is_a_failure(client, pacs):
    pacs.matches = [_study(PATIENT, "1.2.1")]
    pacs.images = 0
    r = client.post("/qr", json=_body(pacs))
    assert len(pacs.moves) == 1
    assert pacs.stored == []
    assert r.status_code == 502
    assert r.json()["operation"] == "C-MOVE"


ISSUER_ERROR = "PACS returned studies that do not share one issuer of the patient ID"


def test_the_query_asks_for_the_issuer(client, pacs):
    pacs.matches = [_study(PATIENT, "1.2.1", IssuerOfPatientID="SITE-A")]
    assert client.post("/qr", json=_body(pacs)).status_code == 200
    assert [_element(raw, 0x0010, 0x0021) for raw in pacs.finds] == [b""]


@pytest.mark.parametrize(
    "issuers",
    [("SITE-A", "SITE-B"), ("SITE-A", None), (None, "SITE-A"), ("SITE-A", ""), ("a", "A")],
)
@pytest.mark.parametrize("filters", [{}, {"modalities": ["CT"], "max_results": 1}])
def test_one_id_from_two_issuers_stops_the_request(client, pacs, caplog, issuers, filters):
    for number, issuer in enumerate(issuers):
        study = _study(PATIENT, f"1.2.{number}", ModalitiesInStudy=["CT", "US"][number])
        if issuer is not None:
            study.IssuerOfPatientID = issuer
        pacs.matches.append(study)
    r = client.post("/qr", json=_body(pacs, **filters))
    assert r.status_code == 502
    assert r.json()["message"] == ISSUER_ERROR
    assert "SITE" not in r.text + caplog.text
    assert pacs.moves == []


@pytest.mark.parametrize("issuers", [("SITE-A", " SITE-A "), (None, ""), (None, None)])
def test_one_issuer_or_none_at_all_is_accepted(client, pacs, issuers):
    for number, issuer in enumerate(issuers):
        study = _study(PATIENT, f"1.2.{number}")
        if issuer is not None:
            study.IssuerOfPatientID = issuer
        pacs.matches.append(study)
    r = client.post("/qr", json=_body(pacs))
    assert r.status_code == 200
    assert len(pacs.moves) == 2


def test_a_study_that_the_pacs_returns_twice_moves_once(client, pacs):
    pacs.matches = [_study(PATIENT, uid) for uid in ("1.2.1", "1.2.2", "1.2.1")]
    r = client.post("/qr", json=_body(pacs))
    assert r.status_code == 200
    assert r.json()["total_count"] == 2
    assert len(r.json()["study_details"]) == 2
    assert [_element(raw, 0x0020, 0x000D) for raw in pacs.moves] == [b"1.2.1\x00", b"1.2.2\x00"]


# --- each way that a PACS can fail has its own message -----------------------


def _refused_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@contextmanager
def _raw_server(answer):
    """A server that takes one connection and does with it what ``answer`` says."""
    with socket.create_server(("127.0.0.1", 0)) as server:

        def serve():
            connection, _ = server.accept()
            with connection:
                connection.recv(4096)
                answer(connection)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        yield server.getsockname()[1]
        thread.join(5)


def _message(client, pacs, **overrides) -> str:
    body = _body(pacs, **overrides)
    del body["c_move_ae_title"]
    r = client.post("/q", json=body)
    assert r.status_code == 502, r.text
    return r.json()["message"]


@pytest.fixture
def short_timeouts(monkeypatch):
    monkeypatch.setattr("config.DIMSE_TIMEOUT", 0.5)
    monkeypatch.setattr("config.ACSE_TIMEOUT", 0.5)


def test_failed_connection_has_its_own_message(client, pacs):
    assert _message(client, pacs, pacs_port=_refused_port()) == "could not connect to PACS"


def test_unknown_host_is_a_failed_connection(client, pacs):
    assert _message(client, pacs, pacs_ip="no-such-host.invalid") == "could not connect to PACS"


def test_rejection_has_its_own_message(client, pacs):
    ae = AE(ae_title="STRICT")
    ae.require_called_aet = True
    ae.add_supported_context(StudyRootQueryRetrieveInformationModelFind)
    server = ae.start_server(("127.0.0.1", 0), block=False)
    try:
        port = server.server_address[1]
        assert _message(client, pacs, pacs_port=port) == "association rejected by PACS"
    finally:
        server.shutdown()


def test_missing_service_has_its_own_message(client, pacs):
    ae = AE(ae_title="PACS")
    ae.add_supported_context(StudyRootQueryRetrieveInformationModelMove)
    server = ae.start_server(("127.0.0.1", 0), block=False)
    try:
        assert _message(client, pacs, pacs_port=server.server_address[1]) == (
            "PACS does not support C-FIND at study level"
        )
    finally:
        server.shutdown()


def test_no_answer_to_the_association_is_a_timeout(client, pacs, short_timeouts):
    with _raw_server(lambda connection: time.sleep(1.5)) as port:
        assert _message(client, pacs, pacs_port=port) == "PACS did not answer in time"


def test_connection_closed_instead_of_an_answer_has_its_own_message(client, pacs):
    with _raw_server(lambda connection: None) as port:
        assert _message(client, pacs, pacs_port=port) == "PACS ended the association"


def test_no_answer_to_the_query_is_a_timeout(client, pacs, short_timeouts):
    pacs.on_request = lambda event: time.sleep(1.5)
    assert _message(client, pacs) == "PACS did not answer in time"


@pytest.mark.parametrize("how", ["abort", "close"])
def test_association_that_the_pacs_ends_has_its_own_message(client, pacs, how):
    def end(event):
        if how == "abort":
            event.assoc.abort()
        else:
            event.assoc.dul.socket.close()

    pacs.on_request = end
    assert _message(client, pacs) == "PACS ended the association"


def test_association_that_ends_before_the_query_has_its_own_message(client, pacs):
    real = dicom_client._open_association

    def open_then_lose(*args):
        link = real(*args)
        pacs.server.active_associations[0].abort()
        deadline = time.monotonic() + 5
        while link.assoc.is_established and time.monotonic() < deadline:
            time.sleep(0.01)
        return link

    with patch.object(dicom_client, "_open_association", side_effect=open_then_lose):
        assert _message(client, pacs) == "PACS ended the association"
    assert pacs.finds == []


def test_response_that_breaks_the_protocol_has_its_own_message(client, pacs):
    # The answer to a C-FIND must be a C-FIND response, not a C-ECHO one.
    def answer(event):
        response = event.request
        message = C_ECHO()
        message.MessageIDBeingRespondedTo = response.MessageID
        message.AffectedSOPClassUID = response.AffectedSOPClassUID
        message.Status = 0x0000
        event.assoc.dimse.send_msg(message, event.context.context_id)
        time.sleep(0.3)

    pacs.on_request = answer
    assert _message(client, pacs) == "PACS sent a response that the gateway cannot read"


# --- a PACS that stops part way through a message -----------------------------


def _ae():
    ae = AE(ae_title="GATEWAY")
    ae.add_requested_context(StudyRootQueryRetrieveInformationModelFind)
    return ae


def _in_time(call):
    """Return what ``call`` returns, or fail if it takes 60 seconds."""
    results = []
    thread = threading.Thread(target=lambda: results.append(call()), daemon=True)
    thread.start()
    thread.join(60)
    assert results, "the request did not end"
    return results[0]


@pytest.fixture
def short_network_timeout(short_timeouts, monkeypatch):
    monkeypatch.setattr("config.NETWORK_TIMEOUT", 0.5)
    # Far longer, so that the network timeout always comes first.
    monkeypatch.setattr("config.DIMSE_TIMEOUT", 45)


@pytest.fixture
def stop_part_way():
    """A handler that starts an answer, and then does nothing until the test ends."""
    end = threading.Event()

    def stop(event):
        # The header announces 256 bytes that never come.
        event.assoc.dul.socket.socket.sendall(b"\x04\x00\x00\x00\x01\x00")
        end.wait(90)

    yield stop
    end.set()


def test_answer_that_stops_part_way_is_a_timeout(
    client, pacs, short_network_timeout, stop_part_way, caplog
):
    pacs.on_request = stop_part_way
    assert _in_time(lambda: _message(client, pacs)) == "PACS did not answer in time"
    assert "stopped part way through a message for 0.5 seconds" in caplog.text


def test_retrieve_whose_answer_stops_part_way_fails_its_study(
    client, pacs, short_network_timeout, stop_part_way
):
    pacs.matches = [_study(PATIENT, "1.2.1"), _study(PATIENT, "1.2.2")]

    def stop_on_the_first(event):
        if pacs.moves == [event.request.Identifier.getvalue()]:
            stop_part_way(event)

    pacs.on_request = stop_on_the_first
    r = _in_time(lambda: client.post("/qr", json=_body(pacs)))
    assert r.status_code == 207
    assert r.json()["success_count"] == 1


def test_answer_that_never_finishes_ends_with_the_dimse_timeout(client, pacs, short_timeouts):
    end = threading.Event()

    def trickle(event):
        connection = event.assoc.dul.socket.socket
        connection.sendall(b"\x04\x00\x00\x00\x01\x00")
        with contextlib.suppress(OSError):
            while not end.wait(0.1):
                connection.sendall(b"\x00")

    pacs.on_request = trickle
    try:
        assert _in_time(lambda: _message(client, pacs)) == "PACS did not answer in time"
    finally:
        end.set()


def test_pacs_that_does_not_answer_receives_an_abort(client, pacs, short_timeouts):
    aborted = threading.Event()

    def on_pdu(event):
        # A lost connection is not enough: this is the abort message itself.
        if isinstance(event.pdu, A_ABORT_RQ):
            aborted.set()

    pacs.server.bind(evt.EVT_PDU_RECV, on_pdu)
    pacs.on_request = lambda event: aborted.wait(10)
    assert _message(client, pacs) == "PACS did not answer in time"
    assert aborted.wait(10)


def test_release_that_the_pacs_asks_for_completes(pacs):
    released = threading.Event()
    pacs.server.bind(evt.EVT_RELEASED, lambda event: released.set())
    link = dicom_client._open_association(_ae(), "C-FIND", "127.0.0.1", pacs.port, "PACS")
    pacs.server.active_associations[0].release()
    assert released.wait(10)
    assert link.assoc.is_released


def test_pacs_that_stops_reading_the_query_is_a_timeout(pacs, short_network_timeout, monkeypatch):
    # Small buffers, so that a query of moderate size fills them.
    def limit_with_a_small_buffer(event, *args):
        event.assoc.dul.socket.socket.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
        limit_transfers(event, *args)

    monkeypatch.setattr(dicom_client, "limit_transfers", limit_with_a_small_buffer)
    pacs.server.socket.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
    wake = threading.Event()
    pacs.server.bind(evt.EVT_ACCEPTED, lambda event: event.assoc.bind(evt.EVT_PDU_RECV, stop))

    def stop(event):
        wake.wait(90)

    def find():
        try:
            return _find(pacs, PATIENT, ["CT"] * 100_000)
        except DicomOperationError as exc:
            return exc.reason

    try:
        assert _in_time(find) == "PACS did not answer in time"
    finally:
        wake.set()


@pytest.fixture
def limited_pair(monkeypatch):
    """A limited socket, its peer with small windows, and the timeouts that it reported."""
    monkeypatch.setattr("services.limited_socket._CHECK_SECS", 0.05)
    timeouts = []
    with socket.socket() as server:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        server.bind(("127.0.0.1", 0))
        server.listen()
        ours = socket.create_connection(server.getsockname())
        ours.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 131072)
        peer, _ = server.accept()
    with LimitedSocket(ours.detach(), 0.5, lambda: timeouts.append(None)) as limited, peer:
        yield limited, peer, timeouts


def test_slow_reader_gets_everything(limited_pair):
    limited, peer, timeouts = limited_pair
    data = bytes(range(256)) * 1600
    received = bytearray()

    def read():
        # So slow that the send buffer has no room again before the limit.
        while len(received) < len(data):
            time.sleep(0.02)
            received.extend(peer.recv(2048))

    thread = threading.Thread(target=read, daemon=True)
    thread.start()
    assert limited.send(data) == len(data)
    thread.join(20)
    assert bytes(received) == data
    assert timeouts == []


def test_send_goes_on_when_the_system_is_short_of_memory(limited_pair, monkeypatch):
    limited, peer, timeouts = limited_pair
    real = socket.socket.send
    calls = []

    def send(self, *args):
        calls.append(None)
        if len(calls) == 1:
            raise BlockingIOError
        return real(self, *args)

    monkeypatch.setattr(socket.socket, "send", send, raising=False)
    assert limited.send(b"abc") == 3
    assert peer.recv(3) == b"abc"
    assert timeouts == []


def test_reader_that_stops_is_a_timeout(limited_pair):
    limited, _, timeouts = limited_pair
    with pytest.raises(TimeoutError):
        limited.send(bytes(1_000_000))
    assert timeouts == [None]


# --- one failed C-MOVE does not take the later studies with it ----------------


def _moved(pacs) -> list[str]:
    return [(_element(raw, 0x0020, 0x000D) or b"").decode().rstrip("\0") for raw in pacs.moves]


def _fail_on(pacs, uids, fail):
    def on_request(event):
        if pacs.moves and _moved(pacs)[-1] in uids:
            fail(event)

    pacs.on_request = on_request


@pytest.mark.parametrize("fail", [lambda e: time.sleep(1.2), lambda e: e.assoc.abort()])
@pytest.mark.parametrize(
    ("failing", "stored"),
    [(["1.2.1"], 2), (["1.2.2"], 2), (["1.2.3"], 2), (["1.2.1", "1.2.2"], 1)],
)
def test_later_studies_move_after_one_fails(client, pacs, short_timeouts, failing, stored, fail):
    uids = ["1.2.1", "1.2.2", "1.2.3"]
    pacs.matches = [_study(PATIENT, uid) for uid in uids]
    _fail_on(pacs, failing, fail)
    r = client.post("/qr", json=_body(pacs))
    assert r.status_code == 207
    assert (r.json()["success_count"], r.json()["total_count"]) == (stored, 3)
    # Each study goes out once, the failed one included.
    assert _moved(pacs) == uids


def test_gateway_stops_asking_after_three_broken_retrieves_in_a_row(client, pacs, caplog):
    uids = ["1.2.1", "1.2.2", "1.2.3", "1.2.4", "1.2.5"]
    pacs.matches = [_study(PATIENT, uid) for uid in uids]
    _fail_on(pacs, uids, lambda e: e.assoc.abort())
    assert client.post("/qr", json=_body(pacs)).status_code == 502
    assert _moved(pacs) == uids[:3]
    for uid in uids[3:]:
        assert f"C-MOVE not sent for UID {uid}" in caplog.text


def test_one_answer_starts_the_count_of_broken_retrieves_again(client, pacs):
    uids = ["1.2.1", "1.2.2", "1.2.3", "1.2.4", "1.2.5"]
    pacs.matches = [_study(PATIENT, uid) for uid in uids]
    _fail_on(pacs, ["1.2.1", "1.2.2", "1.2.4"], lambda e: e.assoc.abort())
    r = client.post("/qr", json=_body(pacs))
    assert (r.json()["success_count"], r.json()["total_count"]) == (2, 5)
    assert _moved(pacs) == uids


def test_studies_share_one_association_while_nothing_fails(client, pacs):
    pacs.matches = [_study(PATIENT, uid) for uid in ("1.2.1", "1.2.2", "1.2.3")]
    assert client.post("/qr", json=_body(pacs)).status_code == 200
    assert pacs.associations == 2  # one for the C-FIND and one for every C-MOVE


def test_pacs_that_goes_away_keeps_the_studies_already_stored(client, pacs, caplog):
    pacs.matches = [_study(PATIENT, uid) for uid in ("1.2.1", "1.2.2", "1.2.3", "1.2.4")]
    real = dicom_client._open_association
    opened = []

    def open_twice(*args):
        opened.append(args)
        if len(opened) > 2:
            raise DicomOperationError("C-MOVE", "could not connect to PACS")
        return real(*args)

    _fail_on(pacs, ["1.2.2"], lambda event: event.assoc.abort())
    with (
        caplog.at_level(logging.WARNING, logger="services.dicom_client"),
        patch.object(dicom_client, "_open_association", side_effect=open_twice),
    ):
        r = client.post("/qr", json=_body(pacs))
    assert r.status_code == 207
    assert (r.json()["success_count"], r.json()["total_count"]) == (1, 4)
    assert _moved(pacs) == ["1.2.1", "1.2.2"]
    # One failed attempt to connect is enough, and the log names every study.
    assert len(opened) == 3
    for uid in ("1.2.2", "1.2.3", "1.2.4"):
        assert f"UID {uid}" in caplog.text
