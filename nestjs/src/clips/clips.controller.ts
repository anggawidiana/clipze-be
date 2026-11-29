import {
  Controller,
  Get,
  HttpException,
  HttpStatus,
  Param,
  Req,
  Res,
  StreamableFile,
} from '@nestjs/common';
import type { Request, Response } from 'express';
import { createReadStream } from 'node:fs';
import { ApiResult } from '../common/api-result.js';
import { SkipResponseWrap } from '../common/decorators/skip-response-wrap.decorator.js';
import { contentDisposition } from '../common/http/content-disposition.js';
import { VIDEO_CONTENT_TYPE } from '../jobs/job-file.constants.js';
import { JobFilesService } from '../jobs/job-files.service.js';
import type { ClipDetailResponse, ClipResponse } from './clip.mapper.js';
import { ClipsService } from './clips.service.js';

interface ByteRange {
  start: number;
  end: number;
}

@Controller('jobs/:jobId/clips')
export class ClipsController {
  constructor(
    private readonly clips: ClipsService,
    private readonly files: JobFilesService,
  ) {}

  @Get()
  list(@Param('jobId') jobId: string): Promise<ApiResult<ClipResponse[]>> {
    return this.clips.listByJob(jobId);
  }

  @Get(':clipId')
  findOne(
    @Param('jobId') jobId: string,
    @Param('clipId') clipId: string,
  ): Promise<ApiResult<ClipDetailResponse>> {
    return this.clips.findOne(jobId, clipId);
  }

  @Get(':clipId/stream')
  @SkipResponseWrap()
  async stream(
    @Param('jobId') jobId: string,
    @Param('clipId') clipId: string,
    @Req() request: Request,
    @Res({ passthrough: true }) response: Response,
  ): Promise<StreamableFile> {
    const clip = await this.clips.findClip(jobId, clipId);
    const filePath = this.files.resolveJobFile(jobId, clip.fileName);
    const fileSize = await this.files.assertFileExists(
      filePath,
      'File klip tidak ditemukan di penyimpanan.',
    );
    const range = this.parseRange(request.headers.range, fileSize);

    response.setHeader('Accept-Ranges', 'bytes');
    response.setHeader('Content-Type', VIDEO_CONTENT_TYPE);

    if (!range) {
      response.setHeader('Content-Length', fileSize);
      return new StreamableFile(createReadStream(filePath));
    }

    response.status(HttpStatus.PARTIAL_CONTENT);
    response.setHeader(
      'Content-Range',
      `bytes ${range.start}-${range.end}/${fileSize}`,
    );
    response.setHeader('Content-Length', range.end - range.start + 1);

    return new StreamableFile(
      createReadStream(filePath, { start: range.start, end: range.end }),
    );
  }

  @Get(':clipId/download')
  @SkipResponseWrap()
  async download(
    @Param('jobId') jobId: string,
    @Param('clipId') clipId: string,
    @Res({ passthrough: true }) response: Response,
  ): Promise<StreamableFile> {
    const clip = await this.clips.findClip(jobId, clipId);
    const filePath = this.files.resolveJobFile(jobId, clip.fileName);
    const fileSize = await this.files.assertFileExists(
      filePath,
      'File klip tidak ditemukan di penyimpanan.',
    );

    response.setHeader('Content-Type', VIDEO_CONTENT_TYPE);
    response.setHeader('Content-Length', fileSize);
    response.setHeader('Content-Disposition', contentDisposition(clip.fileName));

    return new StreamableFile(createReadStream(filePath));
  }

  private parseRange(
    header: string | undefined,
    fileSize: number,
  ): ByteRange | null {
    if (!header) {
      return null;
    }

    const match = /^bytes=(\d*)-(\d*)$/.exec(header.trim());

    if (!match || (match[1] === '' && match[2] === '')) {
      throw this.invalidRange();
    }

    let start: number;
    let end: number;

    if (match[1] === '') {
      const suffixLength = Number(match[2]);
      start = Math.max(fileSize - suffixLength, 0);
      end = fileSize - 1;
    } else {
      start = Number(match[1]);
      end = match[2] ? Math.min(Number(match[2]), fileSize - 1) : fileSize - 1;
    }

    if (
      !Number.isFinite(start) ||
      !Number.isFinite(end) ||
      start > end ||
      start >= fileSize
    ) {
      throw this.invalidRange();
    }

    return { start, end };
  }

  private invalidRange(): HttpException {
    return new HttpException(
      {
        code: 'INVALID_RANGE',
        message: 'Rentang byte yang diminta tidak valid.',
      },
      HttpStatus.REQUESTED_RANGE_NOT_SATISFIABLE,
    );
  }
}
