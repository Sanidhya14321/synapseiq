param vnetId string
param location string
param endpoints array
var zones = union(map(endpoints, endpoint => endpoint.zone), [])
resource dns 'Microsoft.Network/privateDnsZones@2024-06-01' = [for zone in zones: {
  name: zone
  location: 'global'
}]
resource links 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2024-06-01' = [for (zone, index) in zones: {
  parent: dns[index]
  name: 'application-network'
  location: 'global'
  properties: { virtualNetwork: { id: vnetId }, registrationEnabled: false }
}]
resource pe 'Microsoft.Network/privateEndpoints@2024-05-01' = [for endpoint in endpoints: {
  name: '${endpoint.name}-pe'
  location: location
  properties: {
    subnet: { id: '${vnetId}/subnets/endpoints' }
    privateLinkServiceConnections: [{
      name: endpoint.name
      properties: { privateLinkServiceId: endpoint.service, groupIds: [endpoint.group] }
    }]
  }
}]
resource groups 'Microsoft.Network/privateEndpoints/privateDnsZoneGroups@2024-05-01' = [for (endpoint, index) in endpoints: {
  parent: pe[index]
  name: 'default'
  properties: {
    privateDnsZoneConfigs: [{
      name: 'service'
      properties: { privateDnsZoneId: resourceId('Microsoft.Network/privateDnsZones', endpoint.zone) }
    }]
  }
  dependsOn: [dns]
}]
