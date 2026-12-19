mock_provider "aws" {}
variables {
  account_id  = "000000000000"
  alert_email = "offline@example.invalid"
}
run "budget_plan" {
  command = plan
  assert {
    condition     = tonumber(aws_budgets_budget.lab.limit_amount) == 1 && aws_budgets_budget.lab.limit_unit == "USD" && toset([for n in aws_budgets_budget.lab.notification : n.threshold]) == toset([25, 80])
    error_message = "Budget thresholds changed."
  }
}
