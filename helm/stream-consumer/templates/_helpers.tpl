{{- define "stream-consumer.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "stream-consumer.fullname" -}}
{{- printf "%s-%s" .Release.Name (include "stream-consumer.name" .) | trunc 63 | trimSuffix "-" -}}
{{- end -}}