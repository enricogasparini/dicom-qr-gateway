---
type: how-to
audience: Operators and developers with a failed query or retrieve who need to find the cause
---

# Troubleshoot the gateway

For a 500 or 502, take the `X-Correlation-ID` header from the failed response and find it in the logs, where it appears as `cid=`. The lines just before it show the PACS address and the DICOM error. Those lines carry no ID, so on a busy gateway check that the address and patient ID match your request.

For a 400, read the `errors` list in the response, because the gateway does not log it. If the `input` is `bytes`, send the header `Content-Type: application/json`.

Set `DICOM_DEBUG=true` and restart the gateway to log each DICOM message. The logs hold patient IDs at every level, and more patient data at this one, so turn it off afterwards.

## The query or retrieve returns 502

The `message` in the body points to the cause:

| Message | Cause | What to do |
|---|---|---|
| `could not connect to PACS` | Nothing answered at the address and port, or the hostname did not resolve to an IPv4 address | Check the address, port and firewall. The logs give the network error after `TCP Initialisation Error` |
| `association rejected by PACS` | The PACS answered and refused the association, often because it does not know an AE title | Check `pacs_ae_title`, and check that the PACS knows `c_find_ae_title`. The logs give the reason that the PACS sent |
| `PACS does not support C-FIND at study level`, or the same for C-MOVE | The PACS accepted the association but not that operation | Ask whoever runs the PACS to allow the operation for `c_find_ae_title` |
| `PACS did not answer in time` | The PACS sent no answer within `ACSE_TIMEOUT` for the association, or `DIMSE_TIMEOUT` for the query. It may also have stopped part way through a message for `NETWORK_TIMEOUT` | Check that the PACS is running. If it is only slow, raise the timeout that the logs name |
| `PACS ended the association` | The PACS aborted the association or closed the connection before its final answer | Check the PACS logs |
| `PACS sent a response that the gateway cannot read` | The response breaks the DICOM protocol | Report the fault to whoever runs the PACS |
| `PACS did not confirm that any study was stored in full` | Every C-MOVE failed, sent no images, stored only some of them, or got no final answer | Follow [the steps for a 207](#the-retrieve-returns-207), from step 3. Check the destination before you retry, because some images may have arrived |
| `PACS returned a study for a different patient ID, or the same ID written another way` | The PACS returned another patient's study, or wrote the ID in another way. The gateway stops, and retrieves nothing | Find the ID in the PACS and send it [exactly as stored](reference.md#patient-id-check), with the same case and leading zeros. If it already matches, report the fault to whoever runs the PACS |
| `PACS returned studies that do not share one issuer of the patient ID` | The PACS holds the ID for more than one issuer, or gives an issuer for only some studies. [They may belong to different people](reference.md#issuer-check) | Find the patient's studies in the PACS itself. Ask whoever runs the PACS to correct studies that lack an issuer |
| `PACS returned a study without a patient ID` | The gateway cannot tell whose study it is | Report the fault to whoever runs the PACS |
| `PACS returned a study without a Study Instance UID` | The gateway cannot identify the study, so the list would be incomplete | Report the fault to whoever runs the PACS |
| `PACS returned a study that the gateway cannot read` | The PACS sent a match that is empty or damaged | Report the fault to whoever runs the PACS |
| `PACS returned a study without a modality, so the filter cannot be checked` | The request has `modalities`, but the gateway cannot tell whether the study matches | Send the request without `modalities`. For `/qr`, use `/q` first, because without the filter it retrieves every modality |
| `PACS returned status 0xff01` | Version 1.0.0 does not accept this status, which a PACS sends when it does not support an optional query key | Upgrade to a later version |
| `PACS returned status` with another code | The PACS refused the query | Look up the code in the conformance statement for your PACS |

## The retrieve returns 207

1. Read `message`. If it is `Operation completed with warnings`, the destination has every study in full. Find `C-MOVE stored with warnings for UID` in the logs to see which studies to check.
2. If it is `Operation completed, but not every study is confirmed as stored`, find `C-MOVE unconfirmed` in the logs. Check at the destination that each study it names has all its images.
3. Otherwise, find `C-MOVE unsuccessful for UID` or `C-MOVE failed for UID` in the logs, which name each failed study.
4. Check that the PACS knows `c_move_ae_title`, with the right address and port for the destination.
5. For `C-MOVE failed for UID`, the log line ends with the reason. If it is `PACS did not answer in time`, raise `DIMSE_TIMEOUT`. The PACS may still be sending that study, so check the destination before you retry.
6. `C-MOVE not sent for UID` names a study that the gateway never asked for, because it could not open a new association, or because the three before it broke. The line ends with the reason.

## The query returns 404

1. Check the patient ID against the PACS, including case and leading zeros.
2. Remove `modalities` and `max_years_old`. Some PACS [cannot match several modalities](reference.md#limits) in one request. The age filter drops studies with no valid date.

## The browser does not open the documentation

Use a port other than 6000, as the [quick start](../README.md#run-locally) shows.
