data "aws_default_tags" "current" {}

data "aws_ami" "al2023" {
  most_recent = true
  owners      = ["amazon"]

  filter {
    name   = "name"
    values = ["al2023-ami-2023.*-x86_64"]
  }
}

# Generated here, so they never appear in the repository. They do end up in the
# (git-ignored) state file and in instance user data - see the README for why.
resource "random_password" "db" {
  length  = 24
  special = false
}

# Signs the session cookie. Every app instance gets the same value, which is what lets
# a user stay signed in when the load balancer sends the next request to another AZ.
resource "random_password" "secret_key" {
  length  = 48
  special = false
}

resource "random_password" "admin" {
  length  = 20
  special = false
}

# ---- database: one instance, the known single point of failure ----

resource "aws_instance" "db" {
  ami                    = data.aws_ami.al2023.id
  instance_type          = var.instance_type
  subnet_id              = aws_subnet.public[0].id
  vpc_security_group_ids = [aws_security_group.db.id]
  key_name               = var.ssh_key_name

  user_data = templatefile("${path.module}/templates/db-user-data.sh.tftpl", {
    db_name     = var.project
    db_user     = var.project
    db_password = random_password.db.result
  })
  user_data_replace_on_change = true

  metadata_options {
    http_tokens = "required"
  }

  root_block_device {
    volume_type = "gp3"
    volume_size = 10
    encrypted   = true
  }

  tags = { Name = "${local.name}-db" }
}

# ---- app: auto scaling group spread over every AZ, registered with the ALB ----

resource "aws_launch_template" "app" {
  name_prefix            = "${local.name}-app-"
  image_id               = data.aws_ami.al2023.id
  instance_type          = var.instance_type
  key_name               = var.ssh_key_name
  vpc_security_group_ids = [aws_security_group.app.id]

  user_data = base64encode(templatefile("${path.module}/templates/app-user-data.sh.tftpl", {
    image          = var.image
    db_host        = aws_instance.db.private_ip
    db_name        = var.project
    db_user        = var.project
    db_password    = random_password.db.result
    secret_key     = random_password.secret_key.result
    admin_username = var.admin_username
    admin_password = random_password.admin.result
    # Only the load balancer (inside the VPC) may set X-Forwarded-For, which the
    # sign-in rate limit uses as the client address.
    trusted_proxies = var.vpc_cidr
  }))

  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }

  # Provider default_tags do not reach instances the ASG launches; without this the
  # app instances would have no Project tag and be missing from per-project cost reports.
  dynamic "tag_specifications" {
    for_each = ["instance", "volume"]
    content {
      resource_type = tag_specifications.value
      tags          = merge(data.aws_default_tags.current.tags, { Name = "${local.name}-app" })
    }
  }
}

resource "aws_autoscaling_group" "app" {
  name                = "${local.name}-app"
  vpc_zone_identifier = aws_subnet.public[*].id
  target_group_arns   = [aws_lb_target_group.app.arn]
  min_size            = var.app_min_size
  desired_capacity    = var.app_desired_size
  max_size            = var.app_max_size

  # Replace an instance when the ALB says it is unhealthy, not only when EC2 does.
  health_check_type         = "ELB"
  health_check_grace_period = 300

  launch_template {
    id      = aws_launch_template.app.id
    version = aws_launch_template.app.latest_version
  }

  # A new image means a new launch template version; roll it out one instance at a time.
  instance_refresh {
    strategy = "Rolling"
    preferences {
      min_healthy_percentage = 50
      instance_warmup        = 120
    }
  }

  tag {
    key                 = "Name"
    value               = "${local.name}-app"
    propagate_at_launch = true
  }
}
