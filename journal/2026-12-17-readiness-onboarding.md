# 2026-12-17 — Readiness transverse pour l’onboarding

## Contexte

L’onboarding doit vérifier l’accès réel à chaque domaine sans base de données
transverse ni appel métier HTTP depuis le Chat Agent.

## Changement

Media rejoint la composition MCP et la gateway expose un outil de lecture local
qui restitue ses probes bornées pour tous les domaines activés. L’outil reste
protégé par le rôle gateway et une membership tenant valide.

## Impact

Le downstream Media et les scopes associés sont ajoutés au contrat de la
gateway. Aucune donnée métier n’est persistée ou agrégée par ce service.
