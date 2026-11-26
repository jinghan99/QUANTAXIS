import { describe, expect, it, vi } from 'vitest'
import {
  configuredWorkspaces, fallbackConfiguration, parseConfiguration,
  primaryNav, researchNav, type PortalConfiguration,
} from '../../frontend/src/app/navigation'

const configuration: PortalConfiguration = {
  environment: 'dev',
  label: '测试开发环境',
  strategies: {
    funnel: { enabled: true, reason: '' },
    vpa: { enabled: false, reason: '未配置' },
    chanvpa: { enabled: true, reason: '' },
  },
}

describe('portal configuration', () => {
  it('accepts a complete configuration', () => {
    expect(parseConfiguration(configuration)).toEqual(configuration)
  })

  it('rejects incomplete configurations instead of faking defaults', () => {
    expect(() => parseConfiguration(null)).toThrow('门户环境配置缺失或不合法')
    expect(() => parseConfiguration({ ...configuration, label: ' ' })).toThrow()
    expect(() => parseConfiguration({ ...configuration, environment: 'prod2' })).toThrow()
    expect(() => parseConfiguration({ ...configuration, strategies: { funnel: { enabled: true } } })).toThrow()
  })

  it('keeps the fallback disabled until a configuration loads', () => {
    expect(configuredWorkspaces(fallbackConfiguration).every(item => !item.enabled)).toBe(true)
  })
})

describe('workspaces and navigation', () => {
  it('maps configuration onto the two fixed workspaces', () => {
    const entries = configuredWorkspaces(configuration)
    expect(entries.map(item => item.id)).toEqual(['funnel', 'vpa', 'chanvpa'])
    expect(entries[0].enabled).toBe(true)
    expect(entries[1].reason).toBe('未配置')
    expect(entries[1].url).toBe('/strategies/vpa')
    expect(entries[2].enabled).toBe(true)
    expect(entries[2].url).toBe('/strategies/chanvpa')
  })

  it('exposes a unique primary navigation and the research group', () => {
    expect(primaryNav).toHaveLength(6)
    expect(new Set(primaryNav.map(item => item.path)).size).toBe(6)
    expect(primaryNav[0]).toMatchObject({ id: 'cockpit', path: '/' })
    expect(primaryNav).toContainEqual(expect.objectContaining({ id: 'signals', path: '/system/signals' }))
    expect(researchNav.map(item => item.path)).toEqual([
      '/strategies/funnel', '/strategies/funnel/positions', '/strategies/vpa',
      '/strategies/chan', '/strategies/chanvpa',
    ])
  })
})
