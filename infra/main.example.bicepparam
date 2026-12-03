using './main.bicep'

param prefix = readEnvironmentVariable('SYNAPSEIQ_AZURE_PREFIX')
param location = readEnvironmentVariable('SYNAPSEIQ_AZURE_LOCATION')
param entraAdminName = readEnvironmentVariable('SYNAPSEIQ_ENTRA_ADMIN_NAME')
param entraAdminObjectId = readEnvironmentVariable('SYNAPSEIQ_ENTRA_ADMIN_OID')
param workspaceSqlPassword = readEnvironmentVariable('SYNAPSEIQ_BOOTSTRAP_SQL_PASSWORD')
param postgresAdminPassword = readEnvironmentVariable('SYNAPSEIQ_BOOTSTRAP_POSTGRES_PASSWORD')
param notifierAudience = readEnvironmentVariable('SYNAPSEIQ_EXECUTION_AUDIENCE')
param catalogAudience = readEnvironmentVariable('SYNAPSEIQ_ENTRA_API_RESOURCE')
param catalogRefreshUrl = readEnvironmentVariable('SYNAPSEIQ_CATALOG_REFRESH_URL', '')
param catalogCallerObjectId = ''
param curatorCallerObjectId = ''
param selfHostedIrName = readEnvironmentVariable('SYNAPSEIQ_PRIVATE_IR_NAME', '')
param chatModel = readEnvironmentVariable('SYNAPSEIQ_OPENAI_CHAT_MODEL')
param chatVersion = readEnvironmentVariable('SYNAPSEIQ_OPENAI_CHAT_VERSION')
param chatDeploymentSku = readEnvironmentVariable('SYNAPSEIQ_OPENAI_CHAT_SKU')
