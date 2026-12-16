# 在 macOS 的项目根目录执行 source scripts/local.sh。仅写入当前 shell，不写入项目文件。
for feishu_name in FEISHU_APP_ID FEISHU_APP_SECRET FEISHU_APP_TOKEN; do
  printf '粘贴 %s，输入不会回显，回车确认 ' "$feishu_name"
  IFS= read -rs feishu_value
  printf '\n'
  export "$feishu_name=$feishu_value"
done
unset feishu_value feishu_name
export HM_MODE=feishu
python3 -m hm check
