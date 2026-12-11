/**
 * 浏览器级文本截断检测：页面上的关键文本不能被省略号或裁切吃掉。
 *
 * 用法：
 *   PATH=/var/apps/nodejs_v24/target/bin:$PATH node tests/browser/check_text_overflow.mjs
 *   node tests/browser/check_text_overflow.mjs --url "http://127.0.0.1:19091/#/strategies/dragon"
 *
 * 判定：对每个选择器，元素的 scrollWidth 不得超过 clientWidth + 1。
 * 同时扫描英文状态枚举（completed/failed/...）出现在可见文本里即失败。
 * 退出码 0 = 通过；1 = 有截断或英文枚举；2 = 环境不可用。
 */
import { createRequire } from 'node:module'

const require = createRequire(import.meta.url)

const DEFAULT_SELECTORS = ['.stat-value', '.stat-hint', '.stat-label', '.status-tag']
const BANNED_ENUMS = ['completed', 'partial', 'interrupted', 'cancelled', 'queued', 'failed']

function argValue(name, fallback) {
  const index = process.argv.indexOf(`--${name}`)
  return index > 0 && process.argv[index + 1] ? process.argv[index + 1] : fallback
}

function loadPlaywright() {
  const candidates = [
    'playwright',
    '/vol2/1000/fn/workspace/QUANTAXIS/.local/npm/lib/node_modules/@playwright/mcp/node_modules/playwright',
  ]
  for (const path of candidates) {
    try {
      return require(path)
    } catch {
      // 继续尝试下一个位置
    }
  }
  return null
}

async function main() {
  const playwright = loadPlaywright()
  if (!playwright) {
    console.error('unavailable: 未找到 playwright（先安装 @playwright/mcp 与 chromium）')
    return 2
  }
  const url = argValue('url', 'http://127.0.0.1:19091/#/strategies/dragon')
  const waitFor = argValue('wait', '.stat-value')
  const selectors = argValue('selectors', DEFAULT_SELECTORS.join(','))
    .split(',').map(item => item.trim()).filter(Boolean)

  const browser = await playwright.chromium.launch({ headless: true })
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
  const problems = []
  try {
    await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 60000 })
    await page.waitForSelector(waitFor, { timeout: 30000 })
    await page.waitForTimeout(1200)

    const report = await page.evaluate((selectors) => {
      const out = []
      for (const selector of selectors) {
        for (const element of document.querySelectorAll(selector)) {
          const rect = element.getBoundingClientRect()
          const style = getComputedStyle(element)
          out.push({
            selector,
            text: (element.textContent || '').trim().slice(0, 60),
            clientWidth: element.clientWidth,
            scrollWidth: element.scrollWidth,
            rectWidth: Math.round(rect.width),
            overflow: style.overflow,
            textOverflow: style.textOverflow,
            whiteSpace: style.whiteSpace,
            visible: rect.width > 0 && rect.height > 0,
          })
        }
      }
      const bodyText = document.body.innerText
      return { items: out, bodyText }
    }, selectors)

    for (const item of report.items) {
      if (!item.visible) continue
      if (item.scrollWidth > item.clientWidth + 1) {
        problems.push(`截断: ${item.selector} "${item.text}" scroll=${item.scrollWidth} client=${item.clientWidth}`)
      }
      if (item.textOverflow === 'ellipsis' && item.scrollWidth > item.clientWidth + 1) {
        problems.push(`省略号: ${item.selector} "${item.text}"`)
      }
    }
    const found = BANNED_ENUMS.filter(word =>
      new RegExp(`(^|[^A-Za-z_])${word}([^A-Za-z_]|$)`).test(report.bodyText))
    for (const word of found) problems.push(`英文枚举未中文化: ${word}`)

    console.log(JSON.stringify({
      url,
      checked: report.items.length,
      problems,
      samples: report.items.filter(item => item.visible).slice(0, 8),
    }, null, 2))
  } catch (error) {
    problems.push(`运行失败: ${error instanceof Error ? error.message : String(error)}`)
    console.log(JSON.stringify({ url, problems }, null, 2))
  } finally {
    await browser.close()
  }
  return problems.length ? 1 : 0
}

process.exit(await main())
