param lakeAccount string
param hostStorage string
param location string = resourceGroup().location
param sinkEnabled bool = false
resource lake 'Microsoft.Storage/storageAccounts@2023-05-01' existing = { name: lakeAccount }
resource sink 'Microsoft.Storage/storageAccounts@2023-05-01' existing = { name: hostStorage }
resource eventTopic 'Microsoft.EventGrid/systemTopics@2022-06-15' = {
  name: '${lakeAccount}-landing'
  location: location
  identity: { type: 'SystemAssigned' }
  properties: { source: lake.id, topicType: 'Microsoft.Storage.StorageAccounts' }
}
resource sender 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: sink
  name: guid(sink.id, eventTopic.id, 'queue')
  properties: {
    principalId: eventTopic.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', 'c6a89b2d-59bc-44d0-9896-0f6e12d7b80a')
  }
}
resource deadLetterWriter 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: sink
  name: guid(sink.id, eventTopic.id, 'deadletter')
  properties: {
    principalId: eventTopic.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', 'ba92f5b4-2d11-453d-a403-e96b0029c9fe')
  }
}
resource delivery 'Microsoft.EventGrid/systemTopics/eventSubscriptions@2022-06-15' = if (sinkEnabled) {
  parent: eventTopic
  name: 'vendor-ingest'
  properties: {
    eventDeliverySchema: 'EventGridSchema'
    filter: {
      includedEventTypes: ['Microsoft.Storage.BlobCreated']
      subjectBeginsWith: '/blobServices/default/containers/landing/blobs/'
      subjectEndsWith: '.parquet'
      isSubjectCaseSensitive: true
      advancedFilters: [{ operatorType: 'StringIn', key: 'data.api', values: ['PutBlob', 'PutBlockList', 'FlushWithClose'] }]
    }
    deliveryWithResourceIdentity: {
      identity: { type: 'SystemAssigned' }
      destination: { endpointType: 'StorageQueue', properties: { resourceId: sink.id, queueName: 'landing-events', queueMessageTimeToLiveInSeconds: 86400 } }
    }
    deadLetterWithResourceIdentity: {
      identity: { type: 'SystemAssigned' }
      deadLetterDestination: { endpointType: 'StorageBlob', properties: { resourceId: sink.id, blobContainerName: 'deadletter' } }
    }
    retryPolicy: { eventTimeToLiveInMinutes: 1440, maxDeliveryAttempts: 30 }
  }
  dependsOn: [sender, deadLetterWriter]
}
