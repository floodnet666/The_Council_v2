import { test, expect } from '@playwright/test';

test.describe('P0 & P1 - Acessibilidade, Theming e Responsividade', () => {
  test('deve validar token CSS --color-neon-blue, aria-labels e navegação móvel', async ({ page }) => {
    await page.goto('/');

    // 1. Validar P0: A variável CSS --color-neon-blue deve estar definida e computada no :root
    const neonBlueValue = await page.evaluate(() => {
      return getComputedStyle(document.documentElement).getPropertyValue('--color-neon-blue').trim();
    });
    expect(neonBlueValue).not.toBe('');
    expect(neonBlueValue).toBe('#38bdf8');

    // 2. Validar P1 Acessibilidade: Botões e input de chat com aria-label corretos
    const chatInput = page.locator('input[aria-label="Campo de digitação de mensagem"]');
    await expect(chatInput).toBeVisible();

    const uploadButton = page.locator('button[aria-label="Anexar dataset CSV ou Parquet"]');
    await expect(uploadButton).toBeVisible();

    const sendButton = page.locator('button[aria-label="Enviar mensagem ao The Council"]');
    await expect(sendButton).toBeVisible();

    // 3. Validar P1 Responsividade: Em tela móvel, deve exibir botão de menu e abrir o painel lateral
    await page.setViewportSize({ width: 375, height: 667 });

    const mobileMenuButton = page.locator('button[aria-label="Alternar navegação móvel"]');
    await expect(mobileMenuButton).toBeVisible();

    // Clicar no botão para abrir navegação móvel
    await mobileMenuButton.click();

    // Verificar se a barra lateral móvel e o botão de New Session estão visíveis
    const mobileSessionButton = page.locator('button:has-text("New Session")').last();
    await expect(mobileSessionButton).toBeVisible();
  });
});
