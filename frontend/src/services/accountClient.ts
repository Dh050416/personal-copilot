import { http, httpErrorText } from "./http"

/** 导出当前账号全部数据（JSON 文件下载）。 */
export async function exportAccountData(): Promise<void> {
  try {
    const response = await http.get("/api/auth/export", { responseType: "blob", timeout: 120_000 })
    const blob = new Blob([response.data], { type: "application/json" })
    const url = URL.createObjectURL(blob)
    const link = document.createElement("a")
    link.href = url
    link.download = `personalcopilot-export-${new Date().toISOString().slice(0, 10)}.json`
    document.body.appendChild(link)
    link.click()
    link.remove()
    URL.revokeObjectURL(url)
  } catch (error) {
    throw new Error(httpErrorText(error, "数据导出失败"))
  }
}

/** 注销当前账号（校验密码后彻底删除全部数据，不可恢复）。 */
export async function deleteAccount(password: string): Promise<void> {
  try {
    await http.post("/api/auth/delete-account", { password })
  } catch (error) {
    throw new Error(httpErrorText(error, "注销账号失败"))
  }
}
