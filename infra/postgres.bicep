param name string
param location string
param vnetId string
param databaseName string = 'synapseiq'
param skuName string = 'Standard_B1ms'
param adminName string = 'iqoperator'
@secure()
param adminPassword string
param entraAdminName string
param entraAdminObjectId string
@allowed(['User', 'Group', 'ServicePrincipal'])
param entraAdminType string = 'Group'

resource dns 'Microsoft.Network/privateDnsZones@2024-06-01' = {
  name: '${name}.private.postgres.database.azure.com'
  location: 'global'
}
resource dnsLink 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2024-06-01' = {
  parent: dns
  name: 'application-network'
  location: 'global'
  properties: { virtualNetwork: { id: vnetId }, registrationEnabled: false }
}
resource postgres 'Microsoft.DBforPostgreSQL/flexibleServers@2024-08-01' = {
  name: name
  location: location
  sku: { name: skuName, tier: 'Burstable' }
  properties: {
    administratorLogin: adminName
    administratorLoginPassword: adminPassword
    version: '16'
    authConfig: { activeDirectoryAuth: 'Enabled', passwordAuth: 'Enabled', tenantId: tenant().tenantId }
    backup: { backupRetentionDays: 14 }
    storage: { storageSizeGB: 32 }
    network: { delegatedSubnetResourceId: '${vnetId}/subnets/postgres', privateDnsZoneArmResourceId: dns.id }
  }
  dependsOn: [dnsLink]
}
resource admin 'Microsoft.DBforPostgreSQL/flexibleServers/administrators@2024-08-01' = {
  parent: postgres
  name: entraAdminObjectId
  properties: { principalName: entraAdminName, principalType: entraAdminType, tenantId: tenant().tenantId }
}
resource database 'Microsoft.DBforPostgreSQL/flexibleServers/databases@2024-08-01' = {
  parent: postgres
  name: databaseName
  properties: { charset: 'UTF8', collation: 'en_US.utf8' }
}
output host string = postgres.properties.fullyQualifiedDomainName
output database string = database.name
