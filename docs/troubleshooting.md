---
type: how-to
audience: Operators and developers with a failed query or retrieve who need to find the cause
---

# Troubleshoot the gateway

For a 500 or 502, take the `X-Correlation-ID` header from the failed response and find it in the logs, where it appears as `cid=`. The lines just before it show the PACS address and the DICOM error. Those lines carry no ID, so on a busy gateway check that the address and patient ID match your request.

For a 400, read the `errors` list in the response, because the gateway does not log it.

Set `DICOM_DEBUG=true` and restart the gateway to log each DICOM message. The logs hold patient IDs at every level, and more patient data at this one, so turn it off afterwards.

## The query or retrieve returns 502

The `message` in the body points to the cause:

| Message | Cause | What to do |
|---|---|---|
| `association rejected by PACS` | The PACS refused the AE title, or the gateway could not connect or resolve the hostname | Look for `unable to connect to remote` in the logs. If it is there, check the address, port and firewall. If not, check that the PACS knows `c_find_ae_title` |
| `network error connecting to PACS` | The connection raised a network error. This is rare, because most connection failures give the message above | Check the address, port and firewall |
| `PACS returned status 0x-001` | The query timed out, or the PACS ended the association | Look for `DIMSE timeout reached` in the logs. If it is there, raise `DIMSE_TIMEOUT`. If not, check the PACS logs |
| `PACS did not confirm that any study was stored in full` | Every C-MOVE failed, stored only some images, or got no final answer | Follow [the steps for a 207](#the-retrieve-returns-207), from step 2. Check the destination before you retry, because some images may have arrived |
| `PACS cannot filter by modality and returned a study without one` | The request has `modalities`, but the gateway cannot tell whether the study matches | Send the request without `modalities`. For `/qr`, use `/q` first, because without the filter it retrieves every modality |
| `PACS returned status 0xff01` | Version 1.0.0 does not accept this status, which a PACS sends when it does not support an optional query key | Upgrade to a later version |
| `PACS returned status` with another code | The PACS refused the query | Look up the code in the conformance statement for your PACS |

## The retrieve returns 207

1. Read `message`. If it is `Operation completed with warnings`, the destination has every study in full. Find `C-MOVE stored with warnings for UID` in the logs to see which studies to check.
2. Otherwise, find `C-MOVE unsuccessful for UID` or `C-MOVE failed for UID` in the logs, which name each failed study.
3. Check that the PACS knows `c_move_ae_title`, with the right address and port for the destination.
4. If a study fails and all those after it fail too, look for `DIMSE timeout reached` in the logs. If it is there, raise `DIMSE_TIMEOUT`.

## The query returns 404

1. Check the patient ID against the PACS.
2. Remove `modalities` and `max_years_old`. The age filter drops studies with no valid date.

## The browser does not open the documentation

Use a port other than 6000, as the [quick start](../README.md#run-locally) shows.
