// Wdrażany ręcznie w rg-kinoteka. Etap drugi po weryfikacji domen w DNS.
param connectOrigin bool = false
param appName string = 'kinoteka'
param environmentName string = 'kinoteka-env-francecentral'
param logLocation string = 'francecentral'
param hosts array = [
  'kinoteka.net.pl'
  'app.kinoteka.net.pl'
]

var suffix = uniqueString(resourceGroup().id)
var premium = 'Premium_AzureFrontDoor'

resource app 'Microsoft.App/containerApps@2024-03-01' existing = {
  name: appName
}
resource env 'Microsoft.App/managedEnvironments@2024-03-01' existing = {
  name: environmentName
}

resource profile 'Microsoft.Cdn/profiles@2024-02-01' = {
  name: 'kinoteka-edge'
  location: 'global'
  sku: { name: premium }
  properties: {}
}
resource endpoint 'Microsoft.Cdn/profiles/afdEndpoints@2024-02-01' = {
  parent: profile
  name: 'kinoteka-${suffix}'
  location: 'global'
  properties: { enabledState: 'Enabled' }
}
resource domains 'Microsoft.Cdn/profiles/customDomains@2024-02-01' = [for host in hosts: {
  parent: profile
  name: replace(host, '.', '-')
  properties: {
    hostName: host
    tlsSettings: {
      certificateType: 'ManagedCertificate'
      minimumTlsVersion: 'TLS12'
    }
  }
}]
resource waf 'Microsoft.Network/frontDoorWebApplicationFirewallPolicies@2024-02-01' = {
  name: 'kinotekaWaf'
  location: 'global'
  sku: { name: premium }
  properties: {
    policySettings: {
      enabledState: 'Enabled'
      mode: 'Prevention'
      requestBodyCheck: 'Enabled'
    }
    managedRules: {
  managedRuleSets: [
    {
      ruleSetType: 'Microsoft_DefaultRuleSet'
      ruleSetVersion: '2.1'
      ruleSetAction: 'Block'
    }
    {
      ruleSetType: 'Microsoft_BotManagerRuleSet'
      ruleSetVersion: '1.0'
    }
  ]
}
    customRules: {
      rules: [
        {
          name: 'LabDemo'
          priority: 10
          ruleType: 'MatchRule'
          action: 'Block'
          matchConditions: [
            {
              matchVariable: 'RequestUri'
              operator: 'EndsWith'
              matchValue: ['/l7-waf-demo']
            }
          ]
        }
        {
          name: 'RequestsPerMinute'
          priority: 20
          ruleType: 'RateLimitRule'
          rateLimitThreshold: 600
          rateLimitDurationInMinutes: 1
          action: 'Block'
          matchConditions: [
            {
              matchVariable: 'RequestHeader'
              selector: 'Host'
              operator: 'GreaterThan'
              matchValue: ['0']
            }
          ]
        }
      ]
    }
  }
}
resource workspace 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: 'kinoteka-logs-${suffix}'
  location: logLocation
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: 90
  }
}
resource wafLogs 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  scope: profile
  name: 'kinoteka-waf-logs'
  properties: {
    workspaceId: workspace.id
logs: [
  { category: 'FrontDoorWebApplicationFirewallLog', enabled: true }
  { category: 'FrontDoorAccessLog', enabled: true }
  { category: 'FrontDoorHealthProbeLog', enabled: true }
]
  }
}
resource consoleLogs 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = if (connectOrigin) {
  scope: env
  name: 'kinoteka-console-logs'
  properties: {
    workspaceId: workspace.id
    logAnalyticsDestinationType: 'Dedicated'
    logs: [
      { category: 'ContainerAppConsoleLogs', enabled: true }
    ]
  }
}
var domainRefs = [for (host, i) in hosts: { id: domains[i].id }]
resource protection 'Microsoft.Cdn/profiles/securityPolicies@2024-02-01' = if (connectOrigin) {
  parent: profile
  name: 'protect-kinoteka'
  properties: {
    parameters: {
      type: 'WebApplicationFirewall'
      wafPolicy: { id: waf.id }
      associations: [
        { domains: domainRefs, patternsToMatch: ['/*'] }
      ]
    }
  }
}
resource group 'Microsoft.Cdn/profiles/originGroups@2024-02-01' = if (connectOrigin) {
  parent: profile
  name: 'container-apps'
  properties: {
    healthProbeSettings: {
      probePath: '/live'
      probeProtocol: 'Https'
      probeRequestType: 'GET'
      probeIntervalInSeconds: 60
    }
    loadBalancingSettings: {
      sampleSize: 4
      successfulSamplesRequired: 3
      additionalLatencyInMilliseconds: 50
    }
  }
}
resource origin 'Microsoft.Cdn/profiles/originGroups/origins@2024-02-01' = if (connectOrigin) {
  parent: group
  name: 'kinoteka'
  properties: {
    hostName: app.properties.configuration.ingress.fqdn
    // Brak originHostHeader zachowuje domenę przeglądarki również przy sprawdzaniu CSRF.
    httpsPort: 443
    priority: 1
    weight: 1000
    enabledState: 'Enabled'
    enforceCertificateNameCheck: true
    sharedPrivateLinkResource: {
      privateLink: { id: env.id }
      privateLinkLocation: env.location
      groupId: 'managedEnvironments'
      requestMessage: 'Kinoteka L7 Front Door'
    }
  }
}
resource route 'Microsoft.Cdn/profiles/afdEndpoints/routes@2024-02-01' = if (connectOrigin) {
  parent: endpoint
  name: 'kinoteka'
  dependsOn: [origin, protection]
  properties: {
    originGroup: { id: group.id }
    customDomains: domainRefs
    patternsToMatch: ['/*']
    supportedProtocols: ['Http', 'Https']
    httpsRedirect: 'Enabled'
    forwardingProtocol: 'HttpsOnly'
    linkToDefaultDomain: 'Disabled'
    enabledState: 'Enabled'
  }
}
output endpointHost string = endpoint.properties.hostName
output workspaceId string = workspace.id
