import { shallowRef } from 'vue'
import { fallbackConfiguration, type PortalConfiguration } from './navigation'

/** Runtime portal configuration loaded from /portal-config.json in main.ts. */
export const portalConfig = shallowRef<PortalConfiguration>(fallbackConfiguration)
export const portalConfigError = shallowRef<string | null>(null)

export function setPortalConfig(config: PortalConfiguration): void {
  portalConfig.value = config
}

export function setPortalConfigError(message: string): void {
  portalConfigError.value = message
}
