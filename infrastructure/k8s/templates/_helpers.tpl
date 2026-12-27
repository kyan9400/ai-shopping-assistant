{{- define "shop.pod" -}}
automountServiceAccountToken: false
{{- if .Values.pullSecret }}
imagePullSecrets:
  - name: {{ .Values.pullSecret | quote }}
{{- end }}
securityContext:
  runAsNonRoot: true
  runAsUser: 10001
  runAsGroup: 10001
  fsGroup: 10001
  seccompProfile: {type: RuntimeDefault}
{{- end }}
{{- define "shop.container" -}}
securityContext:
  allowPrivilegeEscalation: false
  readOnlyRootFilesystem: true
  capabilities: {drop: ["ALL"]}
volumeMounts:
  - {name: keys, mountPath: /run/secrets, readOnly: true}
  - {name: tmp, mountPath: /tmp}
{{- end }}
{{- define "shop.keys" -}}
volumes:
  - name: tmp
    emptyDir: {sizeLimit: 256Mi}
  - name: keys
    secret:
      secretName: shopping-runtime
      defaultMode: 288
      items:
      {{- range . }}
        - {key: {{ . }}, path: {{ . }}}
      {{- end }}
{{- end }}
{{- define "shop.beat" -}}
exec:
  command: ["python","-c","import os,time;assert time.time()-os.stat('/tmp/{{ .file }}').st_mtime < {{ .seconds }}"]
periodSeconds: 15
timeoutSeconds: 5
failureThreshold: 4
{{- end }}
