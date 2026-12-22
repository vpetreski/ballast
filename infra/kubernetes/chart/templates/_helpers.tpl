{{- define "ballast.labels" -}}
app.kubernetes.io/name: {{ .name }}
app.kubernetes.io/part-of: ballast
app.kubernetes.io/managed-by: {{ .root.Release.Service }}
{{- end }}

{{- define "ballast.podSecurity" -}}
runAsNonRoot: true
runAsUser: {{ . }}
runAsGroup: {{ . }}
fsGroup: {{ . }}
seccompProfile: {type: RuntimeDefault}
{{- end }}

{{- define "ballast.containerSecurity" -}}
readOnlyRootFilesystem: true
allowPrivilegeEscalation: false
capabilities: {drop: [ALL]}
{{- end }}
