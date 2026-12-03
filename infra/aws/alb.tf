resource "aws_lb" "app" {
  name               = local.name
  load_balancer_type = "application"
  subnets            = aws_subnet.public[*].id
  security_groups    = [aws_security_group.alb.id]
}

resource "aws_lb_target_group" "app" {
  name                 = "${local.name}-app"
  port                 = 8000
  protocol             = "HTTP"
  vpc_id               = aws_vpc.main.id
  deregistration_delay = 15

  # /healthz (liveness), not /readyz: the ASG uses this same check to decide which
  # instances to *replace*. With /readyz a database outage would mark every app instance
  # unhealthy and the ASG would terminate healthy servers in a loop. All instances share
  # one database, so routing around a "not ready" instance gains nothing here.
  # 5 s interval x 2 failures: a dead instance is out of rotation in about 10 seconds.
  health_check {
    path                = "/healthz"
    matcher             = "200"
    interval            = 5
    timeout             = 3
    healthy_threshold   = 2
    unhealthy_threshold = 2
  }
}

resource "aws_lb_listener" "http" {
  load_balancer_arn = aws_lb.app.arn
  port              = 80
  protocol          = "HTTP"

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.app.arn
  }
}
