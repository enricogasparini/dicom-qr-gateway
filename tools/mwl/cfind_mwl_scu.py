import pydicom
import json
import requests
import uuid
from pynetdicom import AE, debug_logger
from pynetdicom.sop_class import ModalityWorklistInformationFind
from pydicom.datadict import keyword_for_tag


def clean_tag(tag):
    tag_name = keyword_for_tag(tag)
    if tag_name:
        tag_name = tag_name.replace(" ", "_").replace("/", "").replace("-", "")
        return tag_name
    else:
        return tag


def dicom_to_dict(dataset, is_root=True):
    
    partition_key = str(uuid.uuid4())
    
    data = {}
    for elem in dataset:
        if elem is not None:
            if elem.VR == "SQ":
                if elem.value is not None:
                    key = clean_tag(elem.tag)
                    data[key] = [dicom_to_dict(item, is_root=False) for item in elem]
                else:
                    key = clean_tag(elem.tag)
                    data[key] = None
            else:
                key = clean_tag(elem.tag)
                data[key] = str(elem.value)
    if is_root:
        return {"payload": data}
    else:
        return data



debug_logger()

# Initialise the Application Entity
ae = AE()

# Add a requested presentation context
ae.add_requested_context(ModalityWorklistInformationFind)

# Create our Identifier (query) dataset
ds = pydicom.Dataset()
ds.PatientName = "*"
ds.PatientID = ''
ds.AccessionNumber = ''
ds.RequestedProcedureID = ''
ds.RequestedProcedureDescription = ''
ds.InstitutionalDepartmentName = ''
ds.ReferringPhysicianName = ''
ds.PatientBirthDate = ''
ds.PatientSex = ''
ds.PatientWeight = ''
ds.MedicalAlerts = ''
ds.Allergies = ''
ds.PregnancyStatus = ''
ds.RequestedProcedureDescription = ''
ds.RequestingPhysician = ''
ds.AdmissionID = ''
ds.SpecialNeeds = ''
ds.CurrentPatientLocation = ''
ds.PatientState = ''
ds.RequestedProcedurePriority = ''
ds.PatientTransportArrangements = ''
ds.ConfidentialityConstraintOnPatientDataDescription = ''

# sequence items

ds.ReferencedStudySequence = [pydicom.Dataset()]
itemRSS = ds.ReferencedStudySequence[0]

ds.ReferencedPatientSequence = [pydicom.Dataset()]
itemRPS = ds.ReferencedPatientSequence[0]

ds.RequestedProcedureCodeSequence = [pydicom.Dataset()]
itemRPCS = ds.RequestedProcedureCodeSequence[0]

ds.ScheduledProcedureStepSequence = [pydicom.Dataset()]
itemSPSS = ds.ScheduledProcedureStepSequence[0]
itemSPSS.ScheduledStationAETitle = 'MRSCANNER'
itemSPSS.ScheduledProcedureStepStartDate = '20230522'
itemSPSS.ScheduledProcedureStepStartTime = ''
itemSPSS.ScheduledProcedureStepStatus = ''
itemSPSS.ScheduledProcedureStepID = ''
itemSPSS.ScheduledPerformingPhysicianName = ''
itemSPSS.ScheduledProcedureStepDescription = ''
itemSPSS.ScheduledProtocolCodeSequence = ''
itemSPSS.ScheduledStationName = ''
itemSPSS.Modality = 'MR'
itemSPSS.ScheduledProtocolCodeSequence = ''
itemSPSS.ScheduledProcedureStepStatus = ''
itemSPSS.RequestedContrastAgent = ''
itemSPSS.PreMedication = ''
# Add other dataset elements...

# Associate with peer AE at IP 127.0.0.1 and port 11112
assoc = ae.associate("10.126.32.1", 3320)

if assoc.is_established:
    # Use the C-FIND service to send the identifier
    responses = assoc.send_c_find(ds, ModalityWorklistInformationFind)
    for (status, identifier) in responses:
        if status:
            print("C-FIND query status: 0x{0:04x}".format(status.Status))
            try:
                # Convert DICOM dataset to dictionary
                ds_dict = dicom_to_dict(identifier)

                # Convert dictionary to JSON
                json_data = json.dumps(ds_dict)
                print(json_data)

                # Post JSON data to API endpoint
                api_endpoint = "http://localhost:5186/values"
                headers = {"Content-Type": "application/json"}
                response = requests.post(api_endpoint, data=json_data, headers=headers)
                if response.status_code == 200:
                    print("JSON data posted successfully to the API")
                else:
                    print("Failed to post JSON data to the API")

            except Exception as e:
                print(e)
        else:
            print("Connection timed out, was aborted, or received an invalid response")
    # Release the association
    assoc.release()
else:
    print("Association rejected, aborted, or never connected")
