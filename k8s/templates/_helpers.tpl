{{- define "flask.sharedEnv" }}
- name: APP_SECRET_KEY
  valueFrom:
    secretKeyRef:
      name: flask-secret
      key: flaskAppSecret
- name: GOOGLE_CLIENT_ID
  value: "{{ .Values.auth.google.clientId }}"
- name: GOOGLE_CLIENT_SECRET
  valueFrom:
    secretKeyRef:
      name: {{ .Values.auth.google.secret.name }}
      key: clientSecret
# Behind the ingress: trust X-Forwarded-Proto/Host so OAuth redirect URIs are https://<host>.
- name: TRUST_PROXY_HEADERS
  value: "True"
- name: REDIS_HOST
  value: "{{ .Values.redis.host }}"
- name: REDIS_PORT
  value: "{{ .Values.redis.port }}"
- name: POSTGRES_HOST
  value: "{{ .Values.postgres.host }}"
- name: POSTGRES_PORT
  value: "{{ .Values.postgres.port }}"
- name: POSTGRES_DB
  value: "{{ .Values.postgres.db }}"
- name: POSTGRES_USER
  valueFrom:
    secretKeyRef:
      name: postgres-secret
      key: user
- name: POSTGRES_PASSWORD
  valueFrom:
    secretKeyRef:
      name: postgres-secret
      key: pass
- name: OPENAI_API_KEY
  valueFrom:
    secretKeyRef:
      name: openai-secret-api-key
      key: apiKey
{{- end }}
