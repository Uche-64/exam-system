Put the face detector model here, named blaze_face_short_range.tflite (about 230 KB).
Download it once with PowerShell, from the exam_frontend folder:

Invoke-WebRequest -Uri "https://storage.googleapis.com/mediapipe-models/face_detector/blaze_face_short_range/float16/1/blaze_face_short_range.tflite" -OutFile "public\models\blaze_face_short_range.tflite"

If the file is missing, the app tries the same address online as a fallback.
