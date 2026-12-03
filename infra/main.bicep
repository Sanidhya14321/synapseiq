targetScope = 'resourceGroup'

@minLength(3)
@maxLength(10)
param prefix string
param location string = resourceGroup().location
param entraAdminName string
param entraAdminObjectId string
@allowed(['User', 'Group', 'ServicePrincipal'])
param postgresEntraAdminType string = 'Group'
@secure()
param postgresAdminPassword string
param catalogDatabaseSecretUri string = ''
param agentCheckpointStorageName string = ''
param curatorEvaluatorStorageName string = ''
param backendRuntimeSettings array = []
param curatorRuntimeSettings array = []
param agentRuntimeSettings array = []
param backendKeyVaultSecrets array = []
param curatorKeyVaultSecrets array = []
param agentKeyVaultSecrets array = []
@secure()
param workspaceSqlPassword string
param notifierAudience string
param catalogRefreshUrl string = ''
param catalogAudience string
param catalogCallerObjectId string
param curatorCallerObjectId string
param catalogImage string = ''
param agentImage string = ''
param curatorImage string = ''
param containerRegistryServer string = ''
param operatorIp string = ''
param privateNetwork bool = true
param selfHostedIrName string = ''
param dedicatedSku string = 'DW100c'
param enableDedicated bool = true
param sparkVersion string = '3.5'
param chatModel string
param chatVersion string
param embeddingModel string = 'text-embedding-3-small'
param embeddingVersion string = '1'
param chatDeploymentSku string
param embeddingDeploymentSku string = 'Standard'
param openAiLocation string = location
param logRetentionDays int = 365

var tag = uniqueString(resourceGroup().id)
var lakeName = '${prefix}${tag}'
var hostName = '${prefix}fn${take(tag, 9)}'
var directoryId = tenant().tenantId
var containers = ['retail', 'landing', 'work', 'artifacts', 'state', 'published', 'system']
var principals = ['catalog', 'jobs', 'publisher', 'notifier', 'agent', 'curator', 'author']
var appSpecs = [
  { name: 'catalog', index: 0, image: catalogImage, port: 8000, external: true, settings: backendRuntimeSettings, secrets: concat(backendKeyVaultSecrets, empty(catalogDatabaseSecretUri) ? [] : [{ name: 'application-database', keyVaultUrl: catalogDatabaseSecretUri }]) }
  { name: 'agent', index: 4, image: agentImage, port: 8002, external: true, settings: agentRuntimeSettings, secrets: agentKeyVaultSecrets }
  { name: 'curator', index: 5, image: curatorImage, port: 8001, external: true, settings: curatorRuntimeSettings, secrets: curatorKeyVaultSecrets }
]
var storageBlobContributor = 'ba92f5b4-2d11-453d-a403-e96b0029c9fe'
var storageBlobReader = '2a2b9908-6ea1-4ae2-8e65-a410df84e7d1'
var storageBlobOwner = 'b7e6dc6d-f1e8-4753-8033-0f276bb0955b'

resource ids 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = [for name in principals: {
  name: '${prefix}-${name}'
  location: location
}]

resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: '${prefix}-logs-${tag}'
  location: location
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: logRetentionDays
    features: { disableLocalAuth: true }
  }
}

resource insights 'Microsoft.Insights/components@2020-02-02' = {
  name: '${prefix}-insights-${tag}'
  location: location
  kind: 'web'
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: logs.id
    DisableLocalAuth: true
  }
}

resource vnet 'Microsoft.Network/virtualNetworks@2024-05-01' = {
  name: '${prefix}-network'
  location: location
  properties: {
    addressSpace: { addressPrefixes: ['10.61.0.0/16'] }
    subnets: [
      { name: 'apps', properties: { addressPrefix: '10.61.0.0/23', delegations: [{ name: 'apps', properties: { serviceName: 'Microsoft.App/environments' } }] } }
      { name: 'functions', properties: { addressPrefix: '10.61.2.0/24', delegations: [{ name: 'functions', properties: { serviceName: 'Microsoft.App/environments' } }] } }
      { name: 'postgres', properties: { addressPrefix: '10.61.4.0/27', delegations: [{ name: 'postgres', properties: { serviceName: 'Microsoft.DBforPostgreSQL/flexibleServers' } }] } }
      { name: 'endpoints', properties: { addressPrefix: '10.61.3.0/24', privateEndpointNetworkPolicies: 'Disabled' } }
    ]
  }
}

resource lake 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: lakeName
  location: location
  kind: 'StorageV2'
  sku: { name: 'Standard_LRS' }
  properties: {
    isHnsEnabled: true
    allowBlobPublicAccess: false
    allowSharedKeyAccess: false
    supportsHttpsTrafficOnly: true
    minimumTlsVersion: 'TLS1_2'
    // Selected Networks permits trusted MI services including serverless SQL.
    publicNetworkAccess: 'Enabled'
    networkAcls: {
      bypass: 'AzureServices'
      defaultAction: 'Deny'
      ipRules: empty(operatorIp) ? [] : [{ action: 'Allow', value: operatorIp }]
    }
  }
}
resource blob 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' = {
  parent: lake
  name: 'default'
  properties: {
    deleteRetentionPolicy: { enabled: true, days: 14 }
    containerDeleteRetentionPolicy: { enabled: true, days: 14 }
  }
}
resource lakeContainers 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = [for name in containers: {
  parent: blob
  name: name
  properties: { publicAccess: 'None' }
}]
resource hostStorage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: hostName
  location: location
  kind: 'StorageV2'
  sku: { name: 'Standard_LRS' }
  properties: {
    allowBlobPublicAccess: false
    allowSharedKeyAccess: false
    supportsHttpsTrafficOnly: true
    minimumTlsVersion: 'TLS1_2'
    networkAcls: { bypass: 'AzureServices', defaultAction: 'Deny' }
  }
}
resource hostBlob 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' = {
  parent: hostStorage
  name: 'default'
}
resource deploymentContainer 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: hostBlob
  name: 'deployments'
  properties: { publicAccess: 'None' }
}
resource deadletter 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: hostBlob
  name: 'deadletter'
  properties: { publicAccess: 'None' }
}
resource hostQueues 'Microsoft.Storage/storageAccounts/queueServices@2023-05-01' = {
  parent: hostStorage
  name: 'default'
}
resource queue 'Microsoft.Storage/storageAccounts/queueServices/queues@2023-05-01' = {
  parent: hostQueues
  name: 'landing-events'
}
resource workspace 'Microsoft.Synapse/workspaces@2021-06-01' = {
  name: '${prefix}-${tag}'
  location: location
  identity: { type: 'SystemAssigned' }
  properties: {
    defaultDataLakeStorage: { accountUrl: 'https://${lakeName}.dfs.${environment().suffixes.storage}', filesystem: 'system' }
    managedVirtualNetwork: 'default'
    managedVirtualNetworkSettings: { preventDataExfiltration: privateNetwork }
    publicNetworkAccess: privateNetwork ? 'Disabled' : 'Enabled'
    sqlAdministratorLogin: 'bootstrapadmin'
    sqlAdministratorLoginPassword: workspaceSqlPassword
  }
  dependsOn: [lakeContainers]
}
resource workspaceAdmin 'Microsoft.Synapse/workspaces/administrators@2021-06-01' = {
  parent: workspace
  name: 'activeDirectory'
  properties: {
    administratorType: 'ActiveDirectory'
    login: entraAdminName
    sid: entraAdminObjectId
    tenantId: directoryId
  }
}
resource webIntegrationRuntime 'Microsoft.Synapse/workspaces/integrationRuntimes@2021-06-01' = if (!empty(selfHostedIrName)) {
  parent: workspace
  name: selfHostedIrName
  properties: { type: 'SelfHosted', typeProperties: {} }
}
resource sqlFirewall 'Microsoft.Synapse/workspaces/firewallRules@2021-06-01' = if (!privateNetwork && !empty(operatorIp)) {
  parent: workspace
  name: 'operator'
  properties: { startIpAddress: operatorIp, endIpAddress: operatorIp }
}
resource dedicated 'Microsoft.Synapse/workspaces/sqlPools@2021-06-01' = if (enableDedicated) {
  parent: workspace
  name: 'retaildw'
  location: location
  sku: { name: dedicatedSku }
  properties: { createMode: 'Default' }
}
resource spark 'Microsoft.Synapse/workspaces/bigDataPools@2021-06-01' = {
  parent: workspace
  name: 'retailspark'
  location: location
  properties: {
    sparkVersion: sparkVersion
    nodeSize: 'Small'
    nodeSizeFamily: 'MemoryOptimized'
    nodeCount: 3
    autoPause: { enabled: true, delayInMinutes: 5 }
    autoScale: { enabled: true, minNodeCount: 3, maxNodeCount: 5 }
  }
}
resource vault 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: '${prefix}-${tag}'
  location: location
  properties: {
    tenantId: directoryId
    sku: { family: 'A', name: 'standard' }
    enableRbacAuthorization: true
    enablePurgeProtection: true
    softDeleteRetentionInDays: 14
    publicNetworkAccess: privateNetwork ? 'Disabled' : 'Enabled'
  }
}
resource openAi 'Microsoft.CognitiveServices/accounts@2024-10-01' = {
  name: '${prefix}-${tag}'
  location: openAiLocation
  kind: 'OpenAI'
  sku: { name: 'S0' }
  properties: {
    customSubDomainName: '${prefix}-${tag}'
    publicNetworkAccess: privateNetwork ? 'Disabled' : 'Enabled'
    disableLocalAuth: true
  }
}
resource chat 'Microsoft.CognitiveServices/accounts/deployments@2024-10-01' = {
  parent: openAi
  name: 'chat'
  sku: { name: chatDeploymentSku, capacity: 10 }
  properties: { model: { format: 'OpenAI', name: chatModel, version: chatVersion } }
}
resource embeddings 'Microsoft.CognitiveServices/accounts/deployments@2024-10-01' = {
  parent: openAi
  name: 'embeddings'
  sku: { name: embeddingDeploymentSku, capacity: 10 }
  properties: { model: { format: 'OpenAI', name: embeddingModel, version: embeddingVersion } }
  dependsOn: [chat]
}
module postgres 'postgres.bicep' = {
  name: 'application-postgres'
  params: {
    name: '${prefix}-app-${tag}'
    location: location
    vnetId: vnet.id
    adminPassword: postgresAdminPassword
    entraAdminName: entraAdminName
    entraAdminObjectId: entraAdminObjectId
    entraAdminType: postgresEntraAdminType
  }
}
resource appSecretAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for spec in appSpecs: if (!empty(spec.secrets)) {
  scope: vault
  name: guid(vault.id, ids[spec.index].id, 'application-secrets')
  properties: {
    principalId: ids[spec.index].properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '4633458b-17de-408a-b874-0445c86b69e6')
  }
}]

resource env 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: '${prefix}-apps'
  location: location
  properties: {
    vnetConfiguration: { infrastructureSubnetId: resourceId('Microsoft.Network/virtualNetworks/subnets', vnet.name, 'apps'), internal: privateNetwork }
    workloadProfiles: [{ name: 'Consumption', workloadProfileType: 'Consumption' }]
    appLogsConfiguration: { destination: 'azure-monitor' }
  }
}
module ingressDns 'aca-dns.bicep' = if (privateNetwork) {
  name: 'container-apps-dns'
  params: { domain: env.properties.defaultDomain, ip: env.properties.staticIp, vnetId: vnet.id }
}

resource apps 'Microsoft.App/containerApps@2024-03-01' = [for spec in appSpecs: if (!empty(spec.image)) {
  name: '${prefix}-${spec.name}'
  location: location
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${ids[spec.index].id}': {} } }
  properties: {
    managedEnvironmentId: env.id
    workloadProfileName: 'Consumption'
    configuration: {
      ingress: { external: spec.external, targetPort: spec.port, allowInsecure: false }
      registries: empty(containerRegistryServer) ? [] : [{
        server: containerRegistryServer
        identity: ids[spec.index].id
      }]
      secrets: [for secret in spec.secrets: {
        name: secret.name
        keyVaultUrl: secret.keyVaultUrl
        identity: ids[spec.index].id
      }]
    }
    template: {
      containers: [{
        name: spec.name
        image: spec.image
        resources: { cpu: json('0.5'), memory: '1Gi' }
        volumeMounts: concat(
          spec.name == 'agent' && !empty(agentCheckpointStorageName) ? [{ volumeName: 'state', mountPath: '/var/lib/synapseiq' }] : [],
          spec.name == 'curator' && !empty(curatorEvaluatorStorageName) ? [{ volumeName: 'evaluator', mountPath: '/var/run/synapseiq-evaluator' }] : []
        )
        env: concat([
          { name: 'AZURE_CLIENT_ID', value: ids[spec.index].properties.clientId }
          { name: 'AZURE_OPENAI_ENDPOINT', value: openAi.properties.endpoint }
          { name: 'AZURE_OPENAI_CHAT_DEPLOYMENT', value: chat.name }
          { name: 'AZURE_OPENAI_DEPLOYMENT', value: chat.name }
          { name: 'AZURE_OPENAI_EMBEDDING_DEPLOYMENT', value: embeddings.name }
          { name: 'SYNAPSE_WORKSPACE_ID', value: toLower(workspace.id) }
          { name: 'SYNAPSE_SQL_HOST', value: '${workspace.name}-ondemand.sql.azuresynapse.net' }
          { name: 'SYNAPSE_SQL_DATABASE', value: 'synapseiq' }
          { name: 'SYNAPSE_EXECUTION_URL', value: 'https://${function.name}.azurewebsites.net' }
          { name: 'SYNAPSE_EXECUTION_AUDIENCE', value: notifierAudience }
        ], spec.name == 'catalog' ? [
          { name: 'SYNAPSEIQ_PROFILE', value: 'azure' }
          { name: 'SYNAPSEIQ_MANAGED_IDENTITY_CLIENT_ID', value: ids[0].properties.clientId }
          { name: 'SYNAPSEIQ_AZURE_FUNCTION_URL', value: 'https://${function.name}.azurewebsites.net' }
          { name: 'SYNAPSEIQ_AZURE_FUNCTION_AUDIENCE', value: notifierAudience }
          { name: 'SYNAPSEIQ_ENTRA_TENANT', value: directoryId }
        ] : [
          { name: 'SYNAPSEIQ_BACKEND_URL', value: 'https://${prefix}-catalog.${env.properties.defaultDomain}' }
        ], spec.name == 'agent' ? [
          { name: 'SYNAPSEIQ_MODE', value: 'live' }
          { name: 'SYNAPSEIQ_UI_HOST', value: '0.0.0.0' }
          { name: 'SYNAPSEIQ_CHAT_STATE', value: empty(agentCheckpointStorageName) ? '/tmp/synapseiq-chat.sqlite3' : '/var/lib/synapseiq/chat.sqlite3' }
          { name: 'SYNAPSEIQ_CURATOR_URL', value: 'https://${prefix}-curator.${env.properties.defaultDomain}' }
        ] : [], spec.name == 'curator' ? [
          { name: 'SYNAPSEIQ_PROFILE', value: 'azure' }
          { name: 'CURATOR_OPENAI_ENDPOINT', value: openAi.properties.endpoint }
          { name: 'CURATOR_EMBEDDINGS_DEPLOYMENT', value: embeddings.name }
          { name: 'CURATOR_CHAT_DEPLOYMENT', value: chat.name }
          { name: 'BACKEND_URL', value: 'https://${prefix}-catalog.${env.properties.defaultDomain}' }
          { name: 'BACKEND_AUDIENCE', value: catalogAudience }
          { name: 'EVAL_SUITE_PATH', value: '/app/eval/azure_golden_set.json' }
          { name: 'CHAT_URL', value: 'https://${prefix}-agent.${env.properties.defaultDomain}' }
          { name: 'CURATOR_URL', value: 'https://${prefix}-curator.${env.properties.defaultDomain}' }
          { name: 'SYNAPSE_FUNCTION_URL', value: 'https://${function.name}.azurewebsites.net' }
          { name: 'SYNAPSE_AUDIENCE', value: notifierAudience }
          { name: 'CURATOR_ENTRA_TENANT', value: directoryId }
          { name: 'CURATOR_AUTOMATION_OIDS', value: workspace.identity.principalId }
          { name: 'CURATOR_AUTOMATION_WORKSPACES', value: toLower(workspace.id) }
        ] : [], spec.name == 'curator' && !empty(curatorEvaluatorStorageName) ? [{ name: 'EVAL_TOKEN_FILE', value: '/var/run/synapseiq-evaluator/token' }] : [], spec.name == 'catalog' && !empty(catalogDatabaseSecretUri) ? [{ name: 'SYNAPSEIQ_DATABASE_URL', secretRef: 'application-database' }] : [], spec.settings)
      }]
      volumes: concat(
        spec.name == 'agent' && !empty(agentCheckpointStorageName) ? [{
          name: 'state', storageType: 'AzureFile', storageName: agentCheckpointStorageName
        }] : [],
        spec.name == 'curator' && !empty(curatorEvaluatorStorageName) ? [{
          name: 'evaluator', storageType: 'AzureFile', storageName: curatorEvaluatorStorageName
        }] : []
      )
      scale: { minReplicas: 1, maxReplicas: spec.name == 'agent' ? 1 : 5 }
    }
  }
  dependsOn: [appSecretAccess]
}]

resource plan 'Microsoft.Web/serverfarms@2024-04-01' = {
  name: '${prefix}-flex'
  location: location
  kind: 'functionapp'
  sku: { name: 'FC1', tier: 'FlexConsumption' }
  properties: { reserved: true }
}
resource function 'Microsoft.Web/sites@2024-04-01' = {
  name: '${prefix}-notify-${tag}'
  location: location
  kind: 'functionapp,linux'
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${ids[1].id}': {}
      '${ids[2].id}': {}
      '${ids[3].id}': {}
      '${ids[6].id}': {}
    }
  }
  properties: {
    serverFarmId: plan.id
    httpsOnly: true
    publicNetworkAccess: privateNetwork ? 'Disabled' : 'Enabled'
    virtualNetworkSubnetId: resourceId('Microsoft.Network/virtualNetworks/subnets', vnet.name, 'functions')
    functionAppConfig: {
      deployment: {
        storage: {
          type: 'blobContainer'
          value: '${hostStorage.properties.primaryEndpoints.blob}${deploymentContainer.name}'
          authentication: { type: 'UserAssignedIdentity', userAssignedIdentityResourceId: ids[3].id }
        }
      }
      runtime: { name: 'python', version: '3.12' }
      scaleAndConcurrency: { instanceMemoryMB: 2048, maximumInstanceCount: 40 }
    }
    siteConfig: {
      minTlsVersion: '1.2'
      ftpsState: 'Disabled'
      appSettings: [
        { name: 'AzureWebJobsStorage__accountName', value: hostStorage.name }
        { name: 'AzureWebJobsStorage__credential', value: 'managedidentity' }
        { name: 'AzureWebJobsStorage__clientId', value: ids[3].properties.clientId }
        { name: 'APPLICATIONINSIGHTS_CONNECTION_STRING', value: insights.properties.ConnectionString }
        { name: 'APPLICATIONINSIGHTS_AUTHENTICATION_STRING', value: 'ClientId=${ids[3].properties.clientId};Authorization=AAD' }
        { name: 'AZURE_TENANT_ID', value: directoryId }
        { name: 'NOTIFIER_CLIENT_ID', value: ids[3].properties.clientId }
        { name: 'PUBLISHER_CLIENT_ID', value: ids[2].properties.clientId }
        { name: 'JOB_CLIENT_ID', value: ids[1].properties.clientId }
        { name: 'NOTIFIER_AUDIENCE', value: notifierAudience }
        { name: 'PIPELINE_CALLER_OIDS', value: workspace.identity.principalId }
        { name: 'CATALOG_CALLER_OIDS', value: empty(catalogCallerObjectId) ? ids[0].properties.principalId : '${ids[0].properties.principalId},${catalogCallerObjectId}' }
        { name: 'CURATOR_CALLER_OIDS', value: empty(curatorCallerObjectId) ? ids[5].properties.principalId : '${ids[5].properties.principalId},${curatorCallerObjectId}' }
        { name: 'CATALOG_REFRESH_URL', value: empty(catalogRefreshUrl) ? 'https://${prefix}-catalog.${env.properties.defaultDomain}/admin/refresh' : catalogRefreshUrl }
        { name: 'CATALOG_AUDIENCE', value: catalogAudience }
        { name: 'SYNAPSE_WORKSPACE_ID', value: toLower(workspace.id) }
        { name: 'SYNAPSE_WORKSPACE', value: workspace.name }
        { name: 'SYNAPSE_SQL_HOST', value: '${workspace.name}-ondemand.sql.azuresynapse.net' }
        { name: 'SYNAPSE_SQL_DATABASE', value: 'synapseiq' }
        { name: 'LAKE_ACCOUNT', value: lake.name }
        { name: 'LAKE_RESOURCE_ID', value: lake.id }
        { name: 'AUTHOR_CLIENT_ID', value: ids[6].properties.clientId }
      ]
    }
  }
}

resource wsStorage 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for (name, i) in containers: if (contains(['retail', 'work', 'artifacts', 'system'], name)) {
  scope: lakeContainers[i]
  name: guid(lakeContainers[i].id, workspace.id, name, 'workspace')
  properties: {
    principalId: workspace.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', name == 'retail' ? storageBlobReader : storageBlobContributor)
  }
}]
resource publishedReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: lakeContainers[5]
  name: guid(lakeContainers[5].id, workspace.id, 'read-published')
  properties: {
    principalId: workspace.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', storageBlobReader)
  }
}
resource notifierStorage 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for (name, i) in containers: if (!contains(['artifacts', 'system'], name)) {
  scope: lakeContainers[i]
  name: guid(lakeContainers[i].id, ids[3].id, name)
  properties: {
    principalId: ids[3].properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', name == 'landing' ? storageBlobReader : storageBlobContributor)
  }
}]
resource hostRoles 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for role in [storageBlobOwner, '974c5e8b-45b9-4653-ba55-5f855dd0fb88']: {
  scope: hostStorage
  name: guid(hostStorage.id, ids[3].id, role)
  properties: {
    principalId: ids[3].properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', role)
  }
}]
resource inferenceReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: lakeContainers[3]
  name: guid(lakeContainers[3].id, ids[2].id, 'artifact-reader')
  properties: {
    principalId: ids[2].properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', storageBlobReader)
  }
}
resource openAiUsers 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for i in [4, 5]: {
  scope: openAi
  name: guid(openAi.id, ids[i].id, 'openai-user')
  properties: {
    principalId: ids[i].properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '5e0bd9bd-7b93-4f28-af87-19fc36ad61bd')
  }
}]
resource monitoring 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: insights
  name: guid(insights.id, ids[3].id, 'metrics')
  properties: {
    principalId: ids[3].properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '3913510d-42f4-4e42-8a64-420c390055eb')
  }
}

module network 'private.bicep' = {
  name: 'private-links'
  params: {
    vnetId: vnet.id
    location: location
    endpoints: concat([
      { name: 'lake-blob', service: lake.id, group: 'blob', zone: 'privatelink.blob.${environment().suffixes.storage}' }
      { name: 'lake-dfs', service: lake.id, group: 'dfs', zone: 'privatelink.dfs.${environment().suffixes.storage}' }
      { name: 'host-blob', service: hostStorage.id, group: 'blob', zone: 'privatelink.blob.${environment().suffixes.storage}' }
      { name: 'host-queue', service: hostStorage.id, group: 'queue', zone: 'privatelink.queue.${environment().suffixes.storage}' }
      { name: 'synapse-sql', service: workspace.id, group: 'Sql', zone: 'privatelink.sql.azuresynapse.net' }
      { name: 'synapse-serverless', service: workspace.id, group: 'SqlOnDemand', zone: 'privatelink.sql.azuresynapse.net' }
      { name: 'synapse-dev', service: workspace.id, group: 'Dev', zone: 'privatelink.dev.azuresynapse.net' }
      { name: 'vault', service: vault.id, group: 'vault', zone: 'privatelink.vaultcore.azure.net' }
      { name: 'openai', service: openAi.id, group: 'account', zone: 'privatelink.openai.azure.com' }
    ], privateNetwork ? [{ name: 'function', service: function.id, group: 'sites', zone: 'privatelink.azurewebsites.net' }] : [])
  }
}

resource diag 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'synapse-jobs'
  scope: workspace
  properties: {
    workspaceId: logs.id
    logs: [for category in ['IntegrationPipelineRuns', 'IntegrationActivityRuns', 'IntegrationTriggerRuns', 'BuiltinSqlReqsEnded']: {
      category: category
      enabled: true
    }]
  }
}
resource appDiag 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'app-logs'
  scope: env
  properties: {
    workspaceId: logs.id
    logs: [{ categoryGroup: 'allLogs', enabled: true }]
  }
}

output workspaceId string = toLower(workspace.id)
output workspaceName string = workspace.name
output lakeAccount string = lake.name
output lakeResourceId string = lake.id
output functionApp string = function.name
output notifierUrl string = 'https://${function.name}.azurewebsites.net'
output executionAudience string = notifierAudience
output sqlHost string = '${workspace.name}-ondemand.sql.azuresynapse.net'
output sqlDatabase string = 'synapseiq'
output dedicatedPool string = enableDedicated ? dedicated!.name : ''
output sparkPool string = spark.name
output postgresHost string = postgres.outputs.host
output postgresDatabase string = postgres.outputs.database
output keyVaultUri string = vault.properties.vaultUri
output openAiEndpoint string = openAi.properties.endpoint
output selfHostedIr string = selfHostedIrName
output hostStorage string = hostStorage.name
output catalogClientId string = ids[0].properties.clientId
output notifierPrincipalId string = ids[3].properties.principalId
output workspacePrincipalId string = workspace.identity.principalId
output identities array = [for (name, i) in principals: { purpose: name, name: ids[i].name, principalId: ids[i].properties.principalId, clientId: ids[i].properties.clientId }]

output privateMode bool = privateNetwork

output catalogUrl string = 'https://${prefix}-catalog.${env.properties.defaultDomain}'
output curatorUrl string = 'https://${prefix}-curator.${env.properties.defaultDomain}'
output chatUrl string = 'https://${prefix}-agent.${env.properties.defaultDomain}'
output azureLocation string = location
